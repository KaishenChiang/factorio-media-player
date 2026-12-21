"""Blueprint serialization and geometry, authored for this project."""
from __future__ import annotations
import base64
import json
import math
import zlib
from pathlib import Path

VERSION = (2 << 48) | (1 << 32) | (25 << 16)
RED_IN, GREEN_IN, RED_OUT, GREEN_OUT, COPPER = 1, 2, 3, 4, 5
PIXEL_NAMES = list("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")

def sig(name):
    return {"type": "virtual", "name": "signal-" + name}

def signed32(value):
    return ((int(value) + 2**31) % 2**32) - 2**31

def encode(value):
    data = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
    return "0" + base64.b64encode(zlib.compress(data, 9)).decode("ascii")

def decode(text):
    if not text.startswith("0"):
        raise ValueError("Unsupported blueprint version marker")
    return json.loads(zlib.decompress(base64.b64decode(text[1:])))

def condition(name, comparator, constant, *, green=True):
    return {"first_signal": sig(name), "comparator": comparator,
            "constant": int(constant), "compare_type": "and",
            "first_signal_networks": {"red": not green, "green": green}}

def output(name, value=1, copy=False, *, red=True, green=False):
    return {"signal": sig(name), "copy_count_from_input": copy,
            "constant": int(value), "networks": {"red": red, "green": green}}

class Blueprint:
    def __init__(self, label, description=""):
        self.data = {"item": "blueprint", "label": label, "description": description,
                     "version": VERSION, "entities": [], "wires": [],
                     "icons": [{"index": 1, "signal": {"type": "item", "name": "small-lamp"}}]}
        self.entities = {}
        self.poles = {}
        self._wires = set()
        self.metadata = {}

    def add(self, name, x, y, **fields):
        number = len(self.data["entities"]) + 1
        entity = {"entity_number": number, "name": name,
                  "position": {"x": x, "y": y}, **fields}
        self.data["entities"].append(entity)
        self.entities[number] = entity
        return number

    def connect(self, a, ca, b, cb):
        if a == b and ca == cb:
            return
        endpoints = tuple(sorted(((a, ca), (b, cb))))
        if endpoints not in self._wires:
            self._wires.add(endpoints)
            self.data["wires"].append([a, ca, b, cb])

    def constant(self, x, y, values, description="", enabled=True):
        filters = [{"index": i+1, **sig(n), "quality": "normal", "comparator": "=", "count": signed32(v)}
                   for i, (n, v) in enumerate(values.items()) if v != 0]
        return self.add("constant-combinator", x, y, player_description=description,
                        control_behavior={"is_on": enabled, "sections": {"sections": [{"index": 1, "filters": filters}]}})

    def arithmetic(self, x, y, first, operation, second, result, *, first_red=True, second_green=False, description=""):
        params = {"operation": operation, "output_signal": sig(result)}
        for key, value, green in [("first", first, not first_red), ("second", second, second_green)]:
            if isinstance(value, str):
                params[key+"_signal"] = sig(value)
                params[key+"_signal_networks"] = {"red": not green, "green": green}
            else:
                params[key+"_constant"] = int(value)
        return self.add("arithmetic-combinator", x, y, direction=0, player_description=description,
                        control_behavior={"arithmetic_conditions": params})

    def decider(self, x, y, conditions, outputs, description=""):
        return self.add("decider-combinator", x, y, direction=0, player_description=description,
                        control_behavior={"decider_conditions": {"conditions": conditions, "outputs": outputs}})

    def pole(self, gx, gy):
        key = gx, gy
        if key not in self.poles:
            self.poles[key] = self.add("substation", gx*16-1, gy*16+8)
        return self.poles[key]

    def cover(self, number):
        e = self.entities[number]
        x, y = e["position"]["x"], e["position"]["y"]
        gx = round((x+1)/16)
        gy = round((y-8)/16)
        p = self.pole(gx, gy)
        return p

    def bus(self, number, connector=GREEN_IN):
        p = self.cover(number)
        self.connect(number, connector, p, GREEN_IN)

    def route(self, a, ca, b, cb):
        """Route long circuit runs through dedicated pole relays."""
        def point(n):
            v = self.entities[n]["position"]
            return v["x"], v["y"]
        def vacant(x, y):
            for e in self.entities.values():
                ex, ey = e["position"]["x"], e["position"]["y"]
                halfx = 1 if e["name"] == "substation" else .5
                halfy = 1 if e["name"] in ("substation", "arithmetic-combinator", "decider-combinator") else .5
                if abs(x-ex) < halfx+.49 and abs(y-ey) < halfy+.49:
                    return False
            # Keep the power lattice available before substations are materialized.
            for gx in range(round((x+1)/16)-1, round((x+1)/16)+2):
                for gy in range(round((y-8)/16)-1, round((y-8)/16)+2):
                    if abs(x-(gx*16-1)) < 1.49 and abs(y-(gy*16+8)) < 1.49:
                        return False
            return True
        target = point(b)
        current, connector = a, ca
        guard = 0
        while math.dist(point(current), target) > 8:
            guard += 1
            if guard > 100:
                raise RuntimeError("Cannot route circuit wire")
            x, y = point(current)
            distance = math.dist((x, y), target)
            tx = x + (target[0]-x)*6/distance
            ty = y + (target[1]-y)*6/distance
            candidates = []
            for dx in range(-3, 4):
                for dy in range(-3, 4):
                    nx, ny = math.floor(tx)+.5+dx, math.floor(ty)+.5+dy
                    if math.dist((x,y),(nx,ny)) <= 8 and math.dist((nx,ny),target) < distance-1 and vacant(nx,ny):
                        candidates.append((math.dist((nx,ny),(tx,ty)), nx, ny))
            if not candidates:
                raise RuntimeError(f"No free relay near {tx,ty}")
            _, nx, ny = min(candidates)
            relay = self.add("medium-electric-pole", nx, ny)
            self.connect(current, connector, relay, RED_IN if ca % 2 else GREEN_IN)
            current, connector = relay, RED_IN if ca % 2 else GREEN_IN
        self.connect(current, connector, b, cb)

    def finalize_power(self):
        electrical = [e["entity_number"] for e in self.data["entities"]
                      if e["name"] != "substation"]
        for number in electrical:
            self.cover(number)
        if not self.poles:
            return
        xs = [k[0] for k in self.poles]
        ys = [k[1] for k in self.poles]
        for gx in range(min(xs), max(xs)+1):
            for gy in range(min(ys), max(ys)+1):
                self.pole(gx, gy)
        for (gx, gy), number in list(self.poles.items()):
            for neighbor in [(gx-1, gy), (gx, gy-1)]:
                if neighbor in self.poles:
                    other = self.poles[neighbor]
                    self.connect(number, COPPER, other, COPPER)
                    self.connect(number, GREEN_IN, other, GREEN_IN)
        self.metadata["power_inlet"] = self.poles[min(self.poles)]

    def value(self):
        return {"blueprint": self.data}

    def save(self, folder: Path, stem):
        folder.mkdir(parents=True, exist_ok=True)
        (folder/(stem+".txt")).write_text(encode(self.value()), encoding="ascii")
        (folder/(stem+".json")).write_text(json.dumps(self.value(), indent=2, ensure_ascii=False), encoding="utf-8")
        self.metadata["entity_count"] = len(self.entities)
        self.metadata["blueprint_label"] = self.data["label"]
        (folder/(stem+".meta.json")).write_text(json.dumps(self.metadata, indent=2, ensure_ascii=False), encoding="utf-8")

class Grid:
    """Place vertical combinators on a reserved substation lattice."""
    def __init__(self, top=32, columns=40, bp=None):
        self.top, self.columns, self.index, self.bp = top, columns, 0, bp

    def next(self):
        col = self.index % self.columns
        row = self.index // self.columns
        self.index += 1
        group, inner = divmod(col, 5)
        # Every 16x16 cell reserves x=14..16 and y=7..9 for power infrastructure.
        ygroup, yinner = divmod(row, 4)
        x,y = group*16 + inner*3 + 0.5, self.top + ygroup*16 + [1, 4, 11, 14][yinner]
        if self.bp:
            for e in self.bp.entities.values():
                ex,ey=e["position"]["x"],e["position"]["y"]
                hx=1 if e["name"]=="substation" else .5
                hy=1 if e["name"] in ("substation","arithmetic-combinator","decider-combinator") else .5
                if abs(x-ex)<hx+.49 and abs(y-ey)<hy+.99:
                    return self.next()
        return x,y

def add_clock(bp, stride=4):
    play = bp.constant(-9.5, 0.5, {"P": 1, "T": 1}, "PLAY - enable to start. Disable to stop and reset.", enabled=False)
    timer = bp.decider(-9.5, 3, [condition("P", ">", 0, green=False)],
                       [output("T", copy=True, red=True, green=True)], "CLOCK - simulation tick counter")
    bp.connect(play, RED_IN, timer, RED_IN)
    bp.connect(timer, GREEN_OUT, timer, GREEN_IN)
    # The bus carries P independently of the feedback counter.
    bp.bus(timer, GREEN_OUT)
    # Isolate PLAY so its T seed never contaminates the global counter bus.
    p_gate = bp.arithmetic(-6.5, 1, "P", "+", 0, "P")
    bp.connect(play, RED_IN, p_gate, RED_IN)
    bp.bus(p_gate, GREEN_OUT)
    zero = bp.arithmetic(-6.5, 4, "T", "-", 1, "Z", first_red=False)
    index = bp.arithmetic(-3.5, 1, "Z", "/", stride, "I", first_red=False)
    frame = bp.arithmetic(-3.5, 4, "I", "+", 1, "F", first_red=False)
    shift = bp.arithmetic(-6.5, 11, "I", "%", 32, "J", first_red=False)
    delay = bp.arithmetic(-3.5, 11, "J", "+", 0, "S", first_red=False)
    for number in [zero, index, frame, shift, delay]:
        bp.bus(number)
        bp.bus(number, GREEN_OUT)
    bp.metadata.update(play_entity=play, clock_entity=timer, stride=stride)
    return play, timer
