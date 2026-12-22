"""Registry command documents as the CLI and the check route build them. Standard library only.

A command built here carries an ID derived from its kind, its data and its basis. The CLI builds commands from flags
and suggestions, and the check route builds them for the browser, with this one function, so the same write gets
the same ID from either. Sending it a second time returns the first receipt. The basis is the checkpoint a
suggestion was read at, or the build time of a source registration, because a registration replaces the binding
and the same binding may need sending again after another one replaced it.
"""

from hashlib import sha256
import json


def command_id(kind, data, basis=None):
    material = json.dumps({"kind": kind, "data": data, "basis": basis}, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    return f"cli-{kind}-{sha256(material.encode('utf-8')).hexdigest()[:24]}"


def build(kind, data, basis=None):
    return {"version": 1, "commandId": command_id(kind, data, basis), "kind": kind, "data": data}


def encode(command):
    return json.dumps(command, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def file_name(stamp, number, command):
    """The name --save gives a command file: the UTC time to the microsecond, its place in the run, and its ID."""
    return f"{stamp}-{number:02d}-{command['commandId']}.json"


def file_text(command):
    """A command file's contents, as --save writes them."""
    return json.dumps(command, indent=2, ensure_ascii=False) + "\n"
