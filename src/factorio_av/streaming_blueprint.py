"""Disk-backed ROM payloads and incremental native blueprint serialization.

Keeps entity geometry in memory for wiring checks. Large, immutable reader
control payloads reside in an automatically deleted temporary file. Entity
direction changes after creation remain visible at serialization time.
"""
import base64
import json
import tempfile
import zlib
from .blueprint import Blueprint

def compact(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode('utf-8')

class FoundationTiles:
    def __init__(self, bounds):
        self.bounds = bounds

    def __len__(self):
        x0, y0, x1, y1 = self.bounds
        return (x1-x0+1)*(y1-y0+1)

    def __iter__(self):
        x0, y0, x1, y1 = self.bounds
        for x in range(x0, x1+1):
            for y in range(y0, y1+1):
                yield dict(name='space-platform-foundation', position=dict(x=x, y=y))

class StreamingBlueprint(Blueprint):
    def __init__(self, *args, temporary_dir=None, **kwargs):
        self.compact_export = bool(kwargs.pop('compact_export', False))
        super().__init__(*args, **kwargs)
        self.spool = tempfile.TemporaryFile(dir=temporary_dir, mode='w+b')
        self.payloads = {}
        self.payload_bytes = 0

    def add(self, name, x, y, **fields):
        number = super().add(name, x, y, **fields)
        entity = self.entities[number]
        # Runtime defaults are significant. Keep all circuit fields, including
        # AND grouping, copy_count_from_input=False, network selection and quality.
        # Descriptions remain available to builders that use them during assembly.
        behavior = entity.get('control_behavior')
        if name == 'decider-combinator' and len((behavior or {}).get('decider_conditions', {}).get('outputs', [])) > 4:
            data = compact(behavior)
            self.payloads[number] = (self.spool.tell(), len(data))
            self.spool.write(data)
            self.payload_bytes += len(data)
            entity['control_behavior'] = None
        return number

    def entity_parts(self, entity):
        if entity['name'] == 'constant-combinator':
            for section in entity.get('control_behavior', {}).get('sections', {}).get('sections', []):
                for item in section.get('filters', []):
                    item.setdefault('quality', 'normal')
        payload = self.payloads.get(entity['entity_number'])
        if payload is None:
            yield compact(entity)
            return
        yield b'{'
        for index, (key, value) in enumerate(entity.items()):
            if index:
                yield b','
            yield compact(key)+b':'
            if key == 'control_behavior':
                self.spool.seek(payload[0])
                data = self.spool.read(payload[1])
                if len(data) != payload[1]:
                    raise OSError('Incomplete temporary ROM payload')
                yield data
            else:
                yield compact(value)
        yield b'}'

    def json_parts(self):
        self.spool.flush()
        yield b'{"blueprint":{'
        for index, (key, value) in enumerate(self.data.items()):
            if index:
                yield b','
            yield compact(key)+b':'
            if key in ('entities', 'wires', 'tiles'):
                yield b'['
                for i, entry in enumerate(value):
                    if i:
                        yield b','
                    if key == 'entities':
                        yield from self.entity_parts(entry)
                    else:
                        yield compact(entry)
                yield b']'
            else:
                yield compact(value)
        yield b'}}'

    def save_encoded(self, path):
        # Circuit blueprints contain long runs of similar JSON fields and
        # numeric payloads. Z_FILTERED is lossless and consistently smaller
        # than the default strategy on these ROM-heavy blueprints.
        strategy = zlib.Z_FILTERED if self.compact_export else zlib.Z_DEFAULT_STRATEGY
        compressor = zlib.compressobj(9, zlib.DEFLATED, 15, 8, strategy)
        remainder = b''
        json_bytes = 0
        with open(path, 'wb') as output:
            output.write(b'0')
            def write_encoded(data):
                nonlocal remainder
                data = remainder + data
                size = len(data)//3*3
                if size:
                    output.write(base64.b64encode(data[:size]))
                remainder = data[size:]
            buffer = bytearray()
            for part in self.json_parts():
                json_bytes += len(part)
                buffer.extend(part)
                if len(buffer) >= 131072:
                    write_encoded(compressor.compress(buffer))
                    buffer.clear()
            if buffer:
                write_encoded(compressor.compress(buffer))
            write_encoded(compressor.flush())
            if remainder:
                output.write(base64.b64encode(remainder))
            txt_bytes = output.tell()
        return dict(txt_bytes=txt_bytes, uncompressed_json_bytes=json_bytes)

    def close(self):
        self.spool.close()
