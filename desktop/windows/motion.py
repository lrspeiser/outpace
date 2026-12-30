"""Subset used by Outpace, backed by the official MuJoCo C API compiled without AVX.
The upstream x64 Python extension requires instructions missing on older ARM Windows.
"""

import ctypes as c
import math
import weakref
from pathlib import Path
from types import SimpleNamespace

import numpy as np

root = Path(__file__).resolve().parent
lib = c.CDLL(str(root / "libmujoco.dll"))
bridge = c.CDLL(str(root / "fields.dll"))
P, S, I, F = c.c_void_p, c.c_char_p, c.c_int, c.c_double


def bind(fn, result, *inputs):
    fn.restype = result
    fn.argtypes = inputs
    return fn


__version__ = bind(lib.mj_versionString, S)().decode()
if __version__ != "4.1.0":
    raise ImportError("Outpace needs the matching MuJoCo 4.1.0 runtime")
bind(lib.mj_parseXMLString, P, S, P, S, I)
bind(lib.mj_compile, P, P, P)
bind(lib.mjs_getError, S, P)
bind(lib.mj_deleteSpec, None, P)
bind(lib.mj_loadXML, P, S, P, S, I)
bind(lib.mj_deleteModel, None, P)
bind(lib.mj_makeData, P, P)
bind(lib.mj_deleteData, None, P)
bind(lib.mj_forward, None, P, P)
bind(lib.mj_inverse, None, P, P)
bind(lib.mj_name2id, I, P, I, S)
bind(lib.mj_id2name, S, P, I, I)
bind(lib.mj_contactForce, None, P, P, I, P)
bind(bridge.size_of_field, c.c_longlong, P, S)
bind(bridge.model_field, P, P, S)
bind(bridge.state_field, P, P, S)
bind(bridge.count, I, P)
bind(bridge.elapsed, F, P)
bind(bridge.timestep, F, P)
bind(bridge.warning, I, P)
bind(bridge.object_type, I, I)
bind(bridge.contact_at, I, P, I, P, P)
bind(bridge.advance, None, P, P, I)
mjtObj = SimpleNamespace(
    mjOBJ_BODY=bridge.object_type(0),
    mjOBJ_GEOM=bridge.object_type(1),
    mjOBJ_ACTUATOR=bridge.object_type(2),
)


class Owner:
    def __init__(self, ptr, delete, parent=None):
        if not ptr:
            raise ValueError("MuJoCo allocation failed")
        self.parent = parent
        self.ptr = ptr
        weakref.finalize(self, delete, ptr)


def array(owner, address, shape, kind=F):
    size = math.prod(shape)
    if not size:
        return np.empty(shape, dtype=kind)
    if not address:
        raise ValueError("Missing MuJoCo field")
    mem = (kind * size).from_address(address)
    mem.owner = owner
    return np.ctypeslib.as_array(mem).reshape(shape)


class MjModel:
    @classmethod
    def from_xml_string(cls, xml):
        err = c.create_string_buffer(2048)
        spec = lib.mj_parseXMLString(xml.encode(), None, err, len(err))
        if not spec:
            raise ValueError(err.value.decode(errors="replace"))
        try:
            ptr = lib.mj_compile(spec, None)
            if not ptr:
                raise ValueError(lib.mjs_getError(spec).decode(errors="replace"))
            return cls(ptr)
        finally:
            lib.mj_deleteSpec(spec)

    @classmethod
    def from_xml_path(cls, path):
        err = c.create_string_buffer(2048)
        ptr = lib.mj_loadXML(str(path).encode(), None, err, len(err))
        if not ptr:
            raise ValueError(err.value.decode(errors="replace"))
        return cls(ptr)

    def __init__(self, ptr):
        self.owner = Owner(ptr, lib.mj_deleteModel)
        self.ptr = ptr
        for k in ("nq", "nv", "nu", "njnt", "nbody", "ngeom", "nmocap"):
            setattr(self, k, bridge.size_of_field(ptr, k.encode()))

        def field(k, shape, kind=I):
            return array(self.owner, bridge.model_field(ptr, k.encode()), shape, kind)

        self.opt = SimpleNamespace(
            gravity=field("opt.gravity", (3,), F), timestep=bridge.timestep(ptr)
        )
        self.jnt_range = field("jnt_range", (self.njnt, 2), F)
        self.geom_friction = field("geom_friction", (self.ngeom, 3), F)
        self.geom_bodyid = field("geom_bodyid", (self.ngeom,))
        for k in ("body_jntadr", "body_mocapid"):
            setattr(self, k, field(k, (self.nbody,)))
        for k in ("jnt_qposadr", "jnt_dofadr"):
            setattr(self, k, field(k, (self.njnt,)))

    def lookup(self, kind, key):
        idx = mj_name2id(self, kind, key) if isinstance(key, str) else int(key)
        if idx < 0:
            raise KeyError(key)
        return SimpleNamespace(id=idx, name=mj_id2name(self, kind, idx) or "")

    def body(self, key):
        return self.lookup(mjtObj.mjOBJ_BODY, key)

    def geom(self, key):
        return self.lookup(mjtObj.mjOBJ_GEOM, key)


class Contacts:
    def __init__(self, owner):
        self.owner = owner

    def __getitem__(self, index):
        pair = (I * 2)()
        values = (F * 4)()
        if not bridge.contact_at(self.owner.ptr, index, pair, values):
            raise IndexError(index)
        return SimpleNamespace(
            geom1=pair[0], geom2=pair[1], pos=np.array(values[:3]), dist=values[3]
        )

    @property
    def dist(self):
        return np.array([x.dist for x in self])

    @property
    def geom(self):
        return [(x.geom1, x.geom2) for x in self]


class MjData:
    def __init__(self, m):
        self.ptr = lib.mj_makeData(m.ptr)
        self.owner = Owner(self.ptr, lib.mj_deleteData, m.owner)
        for key, shape in {
            "qpos": (m.nq,),
            "qvel": (m.nv,),
            "qacc": (m.nv,),
            "ctrl": (m.nu,),
            "xipos": (m.nbody, 3),
            "qfrc_inverse": (m.nv,),
            "qfrc_applied": (m.nv,),
            "xfrc_applied": (m.nbody, 6),
            "mocap_pos": (m.nmocap, 3),
        }.items():
            setattr(self, key, array(self.owner, bridge.state_field(self.ptr, key.encode()), shape))
        self.contact = Contacts(self.owner)

    @property
    def time(self):
        return bridge.elapsed(self.ptr)

    @property
    def ncon(self):
        return bridge.count(self.ptr)

    @property
    def warning(self):
        return SimpleNamespace(number=np.array([bridge.warning(self.ptr)]))


def mj_id2name(m, kind, i):
    name = lib.mj_id2name(m.ptr, kind, i)
    return name.decode() if name else None


def mj_name2id(m, kind, name):
    return lib.mj_name2id(m.ptr, kind, name.encode())


def check(m, d):
    if d.owner.parent is not m.owner:
        raise ValueError("Wrong MuJoCo model")


def mj_step(m, d, nstep=1):
    check(m, d)
    bridge.advance(m.ptr, d.ptr, nstep)


def mj_forward(m, d):
    check(m, d)
    lib.mj_forward(m.ptr, d.ptr)


def mj_inverse(m, d):
    check(m, d)
    lib.mj_inverse(m.ptr, d.ptr)


def mj_contactForce(m, d, i, force):
    check(m, d)
    if not 0 <= i < d.ncon:
        raise IndexError(i)
    out = (F * 6)()
    lib.mj_contactForce(m.ptr, d.ptr, i, out)
    force[:] = out[:]
