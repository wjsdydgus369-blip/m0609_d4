class posx(list):
    def __init__(self, *a):
        super().__init__([float(v) for v in (a[0] if len(a) == 1 else a)])


class posj(posx):
    pass
