"""Lets the pure-logic tests run even where the web stack isn't installed (CI has it for real)."""
import importlib.util
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _missing(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is None
    except (ImportError, ValueError):
        return True


def _module(name: str, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


class _Anything:
    def __init__(self, *a, **k):
        pass

    def __call__(self, *a, **k):
        if len(a) == 1 and callable(a[0]) and not k:
            return a[0]
        return lambda fn: fn

    def __getattr__(self, _):
        return _Anything()


if _missing("psycopg"):
    _module("psycopg", Error=Exception)
    _module("psycopg.rows", dict_row=None)
    _module("psycopg.types")
    _module("psycopg.types.json", Jsonb=lambda x: x)
    _module("psycopg_pool", ConnectionPool=_Anything)

if _missing("fastapi"):
    class HTTPException(Exception):
        def __init__(self, status_code, detail=None):
            self.status_code, self.detail = status_code, detail

    _module("fastapi", APIRouter=_Anything, Depends=_Anything(), HTTPException=HTTPException, Request=object,
            File=_Anything(), UploadFile=object, Header=_Anything(), FastAPI=_Anything)
    _module("fastapi.responses", StreamingResponse=object, JSONResponse=object, FileResponse=object)
