package ru.andreyz.memoryservice.missioncontrol;

import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.GetMapping;

@Controller
public class MissionViewController {
    @GetMapping("/ui/agents")
    public String agents() {
        return "agents";
    }
}
