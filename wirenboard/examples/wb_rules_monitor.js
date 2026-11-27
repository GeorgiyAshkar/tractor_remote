// Optional read-only WB demo monitoring. Do not install automatically.
defineRule("huina_1594_sim_status_log", {
    whenChanged: ["huina_1594_sim/online", "huina_1594_sim/ready",
                  "huina_1594_sim/active", "huina_1594_sim/error"],
    then: function (newValue, deviceName, cellName) {
        log("HN1594 SIM {} / {} = {}", deviceName, cellName, newValue);
    }
});
