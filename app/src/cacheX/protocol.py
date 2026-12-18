import struct

K_MAX_MSG = 4096

TAG_NIL = 0
TAG_ERR = 1
TAG_STR = 2
TAG_INT = 3
TAG_DBL = 4
TAG_ARR = 5


class CacheXError(Exception):
    pass


def decode_response(data):
    size = len(data)

    if size < 1:
        raise ValueError("Bad response")

    tag = data[0]

    if tag == TAG_NIL:
        return None, 1

    elif tag == TAG_ERR:
        if size < 9:
            raise ValueError("Bad response")

        code = struct.unpack_from("<i", data, 1)[0]
        length = struct.unpack_from("<I", data, 5)[0]

        if size < 9 + length:
            raise ValueError("Bad response")

        msg = data[9:9 + length].decode("utf-8")

        return CacheXError(f"[{code}] {msg}"), 9 + length

    elif tag == TAG_STR:
        if size < 5:
            raise ValueError("Bad response")

        length = struct.unpack_from("<I", data, 1)[0]

        if size < 5 + length:
            raise ValueError("Bad response")

        value = data[5:5 + length].decode("utf-8")

        return value, 5 + length

    elif tag == TAG_INT:
        if size < 9:
            raise ValueError("Bad response")

        value = struct.unpack_from("<q", data, 1)[0]

        return value, 9

    elif tag == TAG_DBL:
        if size < 9:
            raise ValueError("Bad response")

        value = struct.unpack_from("<d", data, 1)[0]

        return value, 9

    elif tag == TAG_ARR:
        if size < 5:
            raise ValueError("Bad response")

        length = struct.unpack_from("<I", data, 1)[0]

        arr_bytes = 5
        result = []

        for _ in range(length):
            value, consumed = decode_response(
                data[arr_bytes:]
            )

            result.append(value)
            arr_bytes += consumed

        return result, arr_bytes

    else:
        raise ValueError("Unknown tag")

def encode_request(cmd):
    args = [s.encode("utf-8") for s in cmd]

    length = 4

    for s in args:
        length += 4 + len(s)

    if length > K_MAX_MSG:
        raise ValueError("Request too long")

    wbuf = bytearray()

    wbuf.extend(struct.pack("<I", length))
    wbuf.extend(struct.pack("<I", len(args)))

    for s in args:
        wbuf.extend(struct.pack("<I", len(s)))
        wbuf.extend(s)

    return bytes(wbuf)