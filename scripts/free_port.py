"""Print one free TCP port on 127.0.0.1, skipping commonly used ports.

Scans a preferred uncommon range first and falls back to an OS-assigned
ephemeral port. Used by start-server.bat to launch on an idle port. No
SO_REUSEADDR: on Windows a plain bind correctly fails against both wildcard
and specific-address listeners, and against reserved/excluded port ranges.
"""
import socket

COMMON = {
    21, 22, 23, 25, 53, 80, 110, 135, 139, 143, 443, 445, 993, 995,
    1433, 1521, 3000, 3001, 3306, 3389, 4200, 5000, 5001, 5173,
    5432, 5900, 6379, 7000, 7001, 8000, 8001, 8080, 8081, 8443,
    8888, 9000, 9090, 9200, 9300, 11211, 15672, 18080, 27017, 50000,
}
RANGE_START, RANGE_END = 18000, 18999


def is_free(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pick():
    for port in range(RANGE_START, RANGE_END + 1):
        if port not in COMMON and is_free(port):
            return port
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


if __name__ == "__main__":
    print(pick())