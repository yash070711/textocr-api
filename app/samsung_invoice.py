import re


# -----------------------
# CLEAN
# -----------------------
def clean_lines(lines):
    out = []
    for l in lines:
        if not l:
            continue
        l = l.upper().strip()
        l = re.sub(r"\s+", " ", l)
        out.append(l)
    return out


def parse_amt(x):
    try:
        return float(x.replace(",", ""))
    except:
        return 0.0


# -----------------------
# SERVICES
# -----------------------
def extract_services(lines):

    services = []
    capture = False
    buffer = []

    for line in lines:

        if "DETAILS OF SERVICES" in line:
            capture = True
            continue

        if "DETAILS OF SPARES" in line:
            break

        if not capture:
            continue

        buffer.append(line)

    text = " ".join(buffer)

    # find LABOUR COST row
    pattern = re.findall(
        r"(LABOUR COST).*?(\d{6}).*?([\d,.]+\.\d{2}).*?([\d,.]+\.\d{2})",
        text
    )

    for p in pattern:
        services.append({
            "description": p[0],
            "sac_code": p[1],
            "taxable_value": parse_amt(p[2]),
            "total_amount": parse_amt(p[3])
        })

    return services


# -----------------------
# SPARES
# -----------------------
def extract_spares(lines):

    spares = []
    capture = False
    buffer = []

    for line in lines:

        if "DETAILS OF SPARES" in line:
            capture = True
            continue

        if "TOTAL AMOUNT" in line:
            break

        if not capture:
            continue

        buffer.append(line)

    text = " ".join(buffer)

    # part code pattern
    matches = re.findall(
        r"(GH\d{2}-\w+).*?(OLED|BATTERY|KIT).*?(\d{8}).*?(\d).*?([\d,.]+\.\d{2}).*?([\d,.]+\.\d{2})",
        text
    )

    for m in matches:
        spares.append({
            "part_code": m[0],
            "description": m[1],
            "hsn_code": m[2],
            "qty": int(m[3]),
            "taxable_value": parse_amt(m[4]),
            "total_amount": parse_amt(m[5])
        })

    return spares


# -----------------------
# MAIN
# -----------------------
def parse_samsung_invoice(ocr_lines):

    texts = [x["text"] for x in ocr_lines if x.get("text")]
    lines = clean_lines(texts)

    return {
        "brand": "SAMSUNG",
        "details_of_services": extract_services(lines),
        "details_of_spares": extract_spares(lines),
    }
