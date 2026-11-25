class AppError(Exception):
    def __init__(self, status, code, message, detail=None):
        self.status, self.code, self.message = status, code if code.startswith('E_') else 'E_'+code, message
        self.detail = detail or {}
