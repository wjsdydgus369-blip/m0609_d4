class SingleThreadedExecutor:
    def add_node(self, n): pass
    def spin(self): raise RuntimeError("[sim] executor.spin 없음")
MultiThreadedExecutor = SingleThreadedExecutor
