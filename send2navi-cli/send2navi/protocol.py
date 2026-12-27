"""SPK wire format from the DriveSmart reader. No radio or filesystem I/O."""
import struct

class DeviceError(ValueError):
    """The device sent an explicit error. The channel can remain open."""


def varint(n):
    if n < 0: raise ValueError('negative varint')
    out = bytearray()
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    return bytes(out) + bytes([n])


def vint(field, value):
    return varint(field << 3) + varint(value)


def blob(field, value):
    return varint((field << 3) | 2) + varint(len(value)) + value


def device_info(timestamp, sdk=34, request_id=1):
    # InfoRequest: int64 timestamp, repeated enum 1/2/3 (unpacked),
    # fields 3=0, 4=true, 6=SDK, as set by the native RequestDeviceInfo.
    info = vint(1, timestamp) + b''.join(vint(2, n) for n in (1, 2, 3))
    info += vint(3, 0) + vint(4, 1) + vint(6, sdk)
    return vint(1, request_id) + blob(100, info)


def frame(payload):
    return struct.pack('<I', len(payload)) + payload


MAX_FRAME = 1024 * 1024

class StreamFrames:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, chunk):
        self.buffer.extend(chunk)
        result = []
        while len(self.buffer) >= 4:
            size = struct.unpack_from('<I', self.buffer)[0]
            if not 0 < size <= MAX_FRAME:
                raise ValueError(f'invalid frame length {size}')
            if len(self.buffer) < size + 4:
                break
            result.append(bytes(self.buffer[4:4+size]))
            del self.buffer[:4+size]
        return result


def read_varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise ValueError('truncated varint')
        b = data[pos]; pos += 1
        value |= (b & 127) << shift
        if b < 128:
            if value >= 1 << 64:
                raise ValueError('varint overflow')
            return value, pos
    raise ValueError('oversized varint')


def fields(data):
    pos = 0
    while pos < len(data):
        tag, pos = read_varint(data, pos)
        number, wire = tag >> 3, tag & 7
        if not 0 < number < 1 << 29:
            raise ValueError('invalid protobuf field')
        if wire == 0:
            value, pos = read_varint(data, pos)
        elif wire in (1, 2, 5):
            if wire == 2:
                size, pos = read_varint(data, pos)
            else:
                size = 8 if wire == 1 else 4
            if pos + size > len(data):
                raise ValueError('truncated field')
            value = data[pos:pos+size]; pos += size
        else:
            raise ValueError(f'unsupported protobuf wire type {wire}')
        yield number, wire, value


def field_value(items, number, wire):
    return next((v for n,w,v in items if n == number and w == wire), None)


def info_reply(payload):
    items = list(fields(payload))
    if field_value(items, 1, 0) != 1:
        return None
    info = field_value(items, 100, 2)
    if info is None:
        return None
    inner = list(fields(info))
    name = field_value(inner, 1, 2)
    if not name or not name.startswith(b'Garmin DriveSmart'):
        return None
    fw = field_value(inner, 3, 2)
    return name.decode('utf-8', 'replace'), (fw or b'').decode('utf-8','replace')



FILE_INFO = 114
OPEN, BLOCK, CLOSE = 106, 108, 107
UUID = 'b074e11b-2dc1-4202-8b7d-13e17f78f0d1'
PATH = '/org/example/GarminFileRead'
IFACE = 'org.bluez.Profile1'


def request_frame(request_id, kind, body):
    return frame(vint(1, request_id) + blob(kind, body))


def matching_response(payload, request_id, kind):
    items = list(fields(payload))
    if field_value(items, 1, 0) != request_id:
        raise ValueError('response ID mismatch')
    error = field_value(items, 2, 2)
    if error is not None:
        error_fields = list(fields(error))
        code = field_value(error_fields, 1, 0)
        message = field_value(error_fields, 2, 2)
        message = message.decode('utf-8', 'replace') if message else error.hex(' ')
        raise DeviceError(f'Garmin error {code}: {message}')
    inner = field_value(items, kind, 2)
    if inner is None:
        raise ValueError(f'expected response field {kind}, got {[n for n,_,_ in items]}')
    return list(fields(inner))


def decode_info(items):
    name = field_value(items, 1, 2)
    number = field_value(items, 2, 0)
    if number is not None and number >= 1 << 63:
        number -= 1 << 64
    return (None if name is None else name.decode('utf-8', 'replace'), number)


def open_read_body(name):
    # FileReceiver_t::StartInternal sets path (field 1) and READ=1 (field 2).
    return blob(1, name.encode('utf-8')) + vint(2, 1)


def read_block_body(handle, offset, length):
    # TransferNextBlock sets handle, offset and requested length.
    # FileReceiver_t::FillTransferBlock is a no-op, so no field 3 is sent.
    return vint(1, handle) + vint(2, offset) + vint(4, length)



DELETE = 109


def open_write_body(path, length):
    # FileSender::StartInternal, WRITE=2, length, no resume.
    return blob(1,path.encode()) + vint(2,2) + vint(3,length) + vint(8,0) + vint(9,0)


def write_block_body(handle, offset, data):
    return vint(1,handle) + vint(2,offset) + blob(3,data) + vint(4,len(data))
