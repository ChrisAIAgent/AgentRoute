"""Database-free subprocess: stdin request, stdout JSON Lines progress/result."""
import json
import sys
from app.errors import AppError


def main():
    request=json.loads(sys.stdin.readline())
    def emit(value):
        print(json.dumps(value,ensure_ascii=True),flush=True)
    try:
        from app.services.solver import solve
        result=solve(request['snapshot'],request['options'],lambda phase:emit({'phase':phase}))
        emit({'result':result})
    except AppError as exc:
        emit({'error':{'status':exc.status,'code':exc.code,'message':exc.message,'detail':exc.detail}})
        return 1
    return 0


if __name__=='__main__':
    sys.exit(main())
