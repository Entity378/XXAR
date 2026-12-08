def replacement_key(bnk_id, wem_id):
    # A WEM in a bank is stored under "bnk_id|wem_id", since one WEM id can sit in several banks.
    return f"{bnk_id}|{wem_id}" if bnk_id is not None else str(wem_id)


def replacement_wem_id(key, replacement=None):
    # The WEM id as an int: the entry's file_id when it has one, else the end of its key.
    raw_id = replacement.get("file_id") if replacement else None
    if raw_id in (None, ""):
        raw_id = str(key).split("|")[-1]
    try:
        return int(raw_id)
    except (TypeError, ValueError):
        return None
