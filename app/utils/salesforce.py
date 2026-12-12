# Salesforce Account ID normalization (15 -> 18)

SALESFORCE_ID_PREFIX = "00D"
SALESFORCE_ID_15_LEN = 15
SALESFORCE_ID_CHUNK_LEN = 5
SALESFORCE_ID_18_LEN = 18
# Salesforce 15->18 conversion uses a base-32 alphabet to encode case flags.
SALESFORCE_SUFFIX_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"


def normalize_salesforce_customer_id(customer_id: str) -> str:
    if not customer_id.startswith(SALESFORCE_ID_PREFIX):
        raise ValueError(f"customer_id must start with {SALESFORCE_ID_PREFIX}")
    if len(customer_id) not in (SALESFORCE_ID_15_LEN, SALESFORCE_ID_18_LEN):
        raise ValueError("customer_id must be 15 or 18 characters")
    if not customer_id.isalnum():
        raise ValueError("customer_id must be alphanumeric")

    if len(customer_id) == SALESFORCE_ID_18_LEN:
        return customer_id

    suffix = []
    for chunk_start in range(0, SALESFORCE_ID_15_LEN, SALESFORCE_ID_CHUNK_LEN):
        chunk = customer_id[chunk_start : chunk_start + SALESFORCE_ID_CHUNK_LEN]
        bits = 0
        for i, ch in enumerate(chunk):
            if "A" <= ch <= "Z":
                bits |= 1 << i
        suffix.append(SALESFORCE_SUFFIX_CHARS[bits])
    return customer_id + "".join(suffix)
