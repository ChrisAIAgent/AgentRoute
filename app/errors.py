class AppError(Exception):
    def __init__(self, status, code, message, detail=None):
        self.status, self.code, self.message = status, code, message
        self.detail = detail or {}
