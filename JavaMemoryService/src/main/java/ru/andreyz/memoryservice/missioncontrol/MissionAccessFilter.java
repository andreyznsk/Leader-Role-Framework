package ru.andreyz.memoryservice.missioncontrol;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.web.servlet.FilterRegistrationBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.Ordered;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.method.HandlerMethod;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Set;
import java.util.regex.Pattern;

@Configuration(proxyBeanMethods = false)
class MissionAccessFilter implements WebMvcConfigurer {
    private static final String ACCESS = MissionAccessFilter.class.getName() + ".access";

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new HandlerInterceptor() {
            @Override
            public boolean preHandle(HttpServletRequest request, HttpServletResponse response, Object handler)
                    throws IOException {
                if (!(handler instanceof HandlerMethod method)) return true;
                Class<?> controller = method.getBeanType();
                if (controller != MissionController.class && controller != MissionViewController.class) return true;
                String expected = "ingest".equals(method.getMethod().getName()) ? "reporter" : "browser";
                if (expected.equals(request.getAttribute(ACCESS))) return true;
                reject(response, 403, "ACCESS_DENIED");
                return false;
            }
        });
    }
    private static final Pattern LOCAL_HOST = Pattern.compile(
            "(?:localhost|127\\.0\\.0\\.1|\\[::1\\])(?::[0-9]{1,5})?", Pattern.CASE_INSENSITIVE);
    private static final Set<String> LOCAL_ADDRESSES = Set.of("127.0.0.1", "::1", "0:0:0:0:0:0:0:1");

    @Bean
    FilterRegistrationBean<OncePerRequestFilter> missionAccess(
            @Value("${app.mission-control.reporter-token:}") String token) {
        OncePerRequestFilter filter = new OncePerRequestFilter() {
            @Override
            protected void doFilterInternal(HttpServletRequest req, HttpServletResponse res, FilterChain chain)
                    throws ServletException, IOException {
                res.setHeader("Cache-Control", "no-store");
                res.setHeader("Referrer-Policy", "no-referrer");
                res.setHeader("X-Content-Type-Options", "nosniff");
                if ("POST".equals(req.getMethod()) && "/api/agents/events".equals(req.getServletPath())) {
                    if (!authorizedReporter(req, token)) {
                        res.setHeader("WWW-Authenticate", "Bearer");
                        reject(res, 401, "REPORTER_UNAUTHORIZED");
                        return;
                    }
                    if (req.getContentLengthLong() > AgentEventProtocol.MAX_BYTES) {
                        reject(res, 413, "BODY_TOO_LARGE");
                        return;
                    }
                    req.setAttribute(ACCESS, "reporter");
                } else if (!browserAllowed(req)) {
                    reject(res, 403, "LOCAL_BROWSER_REQUIRED");
                    return;
                } else {
                    req.setAttribute(ACCESS, "browser");
                }
                chain.doFilter(req, res);
            }
        };
        var registration = new FilterRegistrationBean<>(filter);
        registration.setOrder(Ordered.HIGHEST_PRECEDENCE);
        registration.addUrlPatterns("/api/agents/*", "/ui/agents", "/ui/agents/*");
        return registration;
    }

    static boolean browserAllowed(HttpServletRequest request) {
        String host = request.getHeader("Host");
        String origin = request.getHeader("Origin");
        String fetchSite = request.getHeader("Sec-Fetch-Site");
        if (!LOCAL_ADDRESSES.contains(request.getRemoteAddr())
                || host == null || !LOCAL_HOST.matcher(host).matches()
                || request.getHeader("Forwarded") != null || request.getHeader("X-Forwarded-For") != null
                || request.getHeader("X-Forwarded-Host") != null
                || (fetchSite != null && !Set.of("same-origin", "none").contains(fetchSite))) return false;
        if (origin == null) return Set.of("GET", "HEAD").contains(request.getMethod());
        return origin.equalsIgnoreCase(request.getScheme() + "://" + host);
    }

    private static boolean authorizedReporter(HttpServletRequest request, String token) {
        String header = request.getHeader("Authorization");
        return !token.isBlank() && header != null && MessageDigest.isEqual(
                ("Bearer " + token).getBytes(StandardCharsets.UTF_8), header.getBytes(StandardCharsets.UTF_8));
    }

    private static void reject(HttpServletResponse response, int status, String code) throws IOException {
        response.setStatus(status);
        response.setContentType("application/json");
        response.getWriter().write("{\"code\":\"" + code + "\"}");
    }
}
