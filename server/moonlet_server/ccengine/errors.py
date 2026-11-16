"""엔진이 HTTP로 돌려주는 오류(code·detail·status). runner·files·workspace가 같이 쓴다."""


class EngineError(Exception):
    def __init__(self, code: str, detail: str, status: int = 400):
        super().__init__(detail)
        self.code, self.detail, self.status = code, detail, status
