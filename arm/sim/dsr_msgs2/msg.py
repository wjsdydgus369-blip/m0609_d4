def __getattr__(name):
    t = type(name, (), {})
    globals()[name] = t
    return t
