import socket
import struct

from .protocol import (
    K_MAX_MSG,
    CacheXError,
    encode_request,
    decode_response
)


class CacheXClient:

    def __init__(self, host="127.0.0.1", port=1234 , timeout=5.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )

        self.sock.settimeout(self.timeout)

        try:
            self.sock.connect((self.host, self.port))
        except OSError:
            self.sock.close()
            raise

    def _read_full(self, n):
        buf = bytearray()

        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))

            if not chunk:
                raise EOFError("Unexpected EOF")

            buf.extend(chunk)

        return bytes(buf)

    def _write_all(self, data):
        self.sock.sendall(data)

    def _send_req(self, cmd):
        wbuf = encode_request(cmd)

        self._write_all(wbuf)

    def _read_res(self):
        header = self._read_full(4)

        length = struct.unpack("<I", header)[0]

        if length > K_MAX_MSG:
            raise ValueError("Response too long")

        body = self._read_full(length)

        value, consumed = decode_response(body)

        if consumed != length:
            raise ValueError("Bad response")

        if isinstance(value, CacheXError):
            raise value

        return value

    def execute(self:CacheXClient, *args):
        if self.sock is None:
            raise ConnectionError("Connection is closed")

        try:
            self._send_req(args)

            return self._read_res()

        except (OSError, EOFError, ValueError):
            self.close()
            raise

    def get(self, key):
        return self.execute("get", key)

    def set(self, key, value):
        return self.execute("set", key, value)

    def delete(self, key):
        return self.execute("del", key)

    def close(self):
        if self.sock is not None:
            sock = self.sock
            self.sock = None
            sock.close()