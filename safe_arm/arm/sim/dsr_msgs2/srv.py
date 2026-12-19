"""가짜 dsr_msgs2.srv: 어떤 이름이든 Request(**값)·Response를 가진 형을 만들어 준다"""


class _Msg:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getattr__(self, k):   # 안 준 칸은 0
        if k.startswith("__"):
            raise AttributeError(k)
        return 0


def __getattr__(name):
    t = type(name, (), {"Request": type(name + "_Request", (_Msg,), {}), "Response": type(name + "_Response", (_Msg,), {})})
    globals()[name] = t
    return t
