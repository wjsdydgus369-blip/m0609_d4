"""가짜 rcl_interfaces.msg.Log (12-18, log_relay 시험용)"""


class _Time:
    def __init__(self):
        self.sec, self.nanosec = 0, 0


class Log:
    DEBUG, INFO, WARN, ERROR, FATAL = 10, 20, 30, 40, 50

    def __init__(self):
        self.stamp = _Time()
        self.level, self.name, self.msg, self.file, self.function, self.line = 0, "", "", "", "", 0
