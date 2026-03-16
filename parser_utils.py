import pandas as pd
from typing import List, Dict, Any, Optional
from . import GameLogs_pb2 as pb


# -------------------------
#   LOW-LEVEL FIELD EXTRACTOR
# -------------------------
def protobuf_to_dict(msg) -> dict:
    """
    Convert any protobuf message (including nested oneofs)
    into a clean Python dict.
    """
    out = {}

    for field, value in msg.ListFields():
        name = field.name

        if field.label == field.LABEL_REPEATED:
            # List of primitives or nested messages
            if field.type == field.TYPE_MESSAGE:
                out[name] = [protobuf_to_dict(v) for v in value]
            else:
                out[name] = list(value)
        else:
            if field.type == field.TYPE_MESSAGE:
                out[name] = protobuf_to_dict(value)
            else:
                out[name] = value

    return out

def flatten_packet_bunches(packet_dict: dict) -> List[dict]:
    """
    Takes a parsed packet dict (already protobuf_to_dict output)
    and flattens its 'bunches' repeated field:
        
    Input:
    packet_dict = {
        ts: ...,
        ind: ...,
        frame: ...,
        header: {...},
        bunches: [
            {bunch fields...},
            {bunch fields...}
        ]
    }

    Output:
    [
        { ts, ind, frame, header.*, bunch.* },
        { ts, ind, frame, header.*, bunch.* }
    ]
    """
    if "bunches" not in packet_dict or not packet_dict["bunches"]:
        return []

    base = packet_dict.copy()
    bunch_list = base.pop("bunches")  # remove bunch list

    rows = []
    for b in bunch_list:
        row = base.copy()
        # flatten bunch dict into the row
        for k, v in b.items():
            row[f"bunch_{k}"] = v
        rows.append(row)

    return rows


# -------------------------
#   CORE PARSER
# -------------------------
class RingBufferParser:
    def __init__(self, buf: pb.RingBufferLog):
        self.buf = buf

    @classmethod
    def from_file(cls, path: str) -> "RingBufferParser":
        buf = pb.RingBufferLog()
        with open(path, "rb") as f:
            buf.ParseFromString(f.read())
        return cls(buf)

    # -------------------------
    #   MAIN UNIFIED PARSE
    # -------------------------
    def parse_entries(self) -> List[Dict[str, Any]]:
        rows = []

        for entry in self.buf.entries:
            if entry.HasField("packet"):
                row = protobuf_to_dict(entry.packet)
                row["entry_type"] = "packet"
                rows.append(row)

            elif entry.HasField("event"):
                ev = entry.event
                row = protobuf_to_dict(ev)
                row["entry_type"] = "event"

                # event payload type
                payload_field = ev.WhichOneof("payload")
                row["event_type"] = payload_field

                if payload_field:
                    payload_msg = getattr(ev, payload_field)
                    row["payload"] = protobuf_to_dict(payload_msg)

                rows.append(row)

            elif entry.HasField("network_stat"):
                ns = entry.network_stat
                row = protobuf_to_dict(ns)
                row["entry_type"] = "network_stat"
                rows.append(row)




        return rows
    
    


    # -------------------------
    #   EXPORTED DATAFRAME BUILDER
    # -------------------------
    def to_dataframe(self, mode: str = "all"):
        rows = self.parse_entries()

        # -------------------------
        # 1. FULL CATEGORIES
        # -------------------------
        if mode == "events_all":
            return pd.DataFrame([r for r in rows if r["entry_type"] == "event"])

        if mode == "packets_all":
            return pd.DataFrame([r for r in rows if r["entry_type"] == "packet"])

        # -------------------------
        # 2. SPECIFIC EVENT GROUPS
        # -------------------------
        if mode == "events_basic":
            return pd.DataFrame([
                r for r in rows
                if r["entry_type"] == "event"
                and r.get("event_type") in {"movement", "weapon", "health"}
            ])

        if mode == "events_cheat":
            return pd.DataFrame([
                r for r in rows
                if r["entry_type"] == "event"
                and r.get("event_type") == "cheat"
            ])

        # Specific individual event types
        if mode.startswith("event_"):
            event_type = mode.replace("event_", "")
            return pd.DataFrame([
                r for r in rows
                if r["entry_type"] == "event"
                and r.get("event_type") == event_type
            ])

        # -------------------------
        # 3. PACKET COMPONENT MODES
        # -------------------------
        if mode == "packet_header":
            return pd.DataFrame([
                r["header"]
                for r in rows
                if r["entry_type"] == "packet" and "header" in r
            ])

        if mode == "packet_notification_header":
            return pd.DataFrame([
                r["notification"]["header"]
                for r in rows
                if r["entry_type"] == "packet"
                and "notification" in r
                and "header" in r["notification"]
            ])

        if mode == "packet_connection_error":
            return pd.DataFrame([
                r["connection_error"]
                for r in rows
                if r["entry_type"] == "packet"
                and "connection_error" in r
            ])

        # Flat bunch rows (ALL bunches)
        if mode == "packet_bunches":
            out = []
            for r in rows:
                if r["entry_type"] == "packet" and "bunches" in r:
                    out.extend(flatten_packet_bunches(r))
            return pd.DataFrame(out)

        # -------------------------
        # 4. FILTERED BUNCHES
        # -------------------------
        if mode.startswith("packet_bunches_filtered"):
            # Example: packet_bunches_filtered:bopen=True
            _, rule = mode.split(":", 1)

            # parse rule as key=val
            key, val = rule.split("=")

            # auto-detect int/bool/str
            if val.lower() in ["true", "false"]:
                val = val.lower() == "true"
            elif val.isdigit():
                val = int(val)

            filtered = []
            for r in rows:
                if r["entry_type"] == "packet" and "bunches" in r:
                    flat_bunches = flatten_packet_bunches(r)
                    for b in flat_bunches:
                        if f"bunch_{key}" in b and b[f"bunch_{key}"] == val:
                            filtered.append(b)

            return pd.DataFrame(filtered)

        # -------------------------
        # FALLBACK
        # -------------------------
        return pd.DataFrame(rows)
