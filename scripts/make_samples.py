"""Draw fictitious claim packs as scans and phone photos, for demos and end-to-end tests without the claims pack.

Every person, policy and hospital here is invented. `samples/index.json` holds the expected answer for each pack,
worked out by hand from the policy limits.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent / "samples"
W, H = 1240, 1754
LATIN = ["DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
HINDI = ["/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"]
CORE = {
    "DEMO0001": {
        "plan": "SMART",
        "memberName": "Rohit Kelkar",
        "dateOfBirth": "1979-05-02",
        "sumInsured": 400000,
        "firstPolicyStartDate": "2022-03-01",
    },
    "DEMO0002": {
        "plan": "SENIOR",
        "memberName": "Sudha Varma",
        "dateOfBirth": "1954-11-20",
        "sumInsured": 500000,
        "firstPolicyStartDate": "2021-01-15",
    },
    "DEMO0003": {
        "plan": "FAMILY",
        "memberName": "Farhan Qureshi",
        "dateOfBirth": "1988-07-09",
        "sumInsured": 300000,
        "firstPolicyStartDate": "2023-06-10",
    },
    "DEMO0004": {
        "plan": "SMART",
        "memberName": "Gita Sharma",
        "dateOfBirth": "1981-02-14",
        "sumInsured": 500000,
        "firstPolicyStartDate": "2021-08-01",
    },
    "DEMO0005": {
        "plan": "FAMILY",
        "memberName": "Meher Contractor",
        "dateOfBirth": "1992-09-30",
        "sumInsured": 300000,
        "firstPolicyStartDate": "2025-12-01",
    },
}
PLAN_NAMES = {"SMART": "Starr Smart Health", "SENIOR": "Starr Senior Care", "FAMILY": "Starr Family Floater"}


def font(size: int, hindi: bool = False) -> ImageFont.FreeTypeFont:
    for path in HINDI if hindi else LATIN:
        try:
            return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.RAQM if hindi else None)
        except (OSError, ImportError):
            continue
    raise SystemExit("Install fonts-dejavu and fonts-noto-core to draw the samples")


def draw(title: list[str], rows: list[tuple[str, str]], hindi: bool = False) -> Image.Image:
    page = Image.new("RGB", (W, H), "white")
    pen = ImageDraw.Draw(page)
    y = 110
    for index, text in enumerate(title):
        pen.text((110, y), text, font=font(40 if index == 0 else 27, hindi), fill="#111")
        y += 66 if index == 0 else 48
    y += 24
    for label, value in rows:
        if label == "-":
            pen.line((110, y + 6, W - 110, y + 6), fill="#666", width=2)
            y += 26
            continue
        pen.text((110, y), label, font=font(27, hindi), fill="#111")
        if value:
            pen.text((W - 130, y), value, font=font(27), fill="#111", anchor="ra")
        y += 52
    return page


def scan(page: Image.Image, seed: int) -> Image.Image:
    rng = random.Random(seed)
    page = page.rotate(rng.uniform(-0.7, 0.7), fillcolor="white", resample=Image.Resampling.BICUBIC)
    noise = Image.effect_noise(page.size, 22).convert("RGB")
    return Image.blend(page, noise, 0.07).filter(ImageFilter.GaussianBlur(0.5))


def photo(card: Image.Image, seed: int) -> Image.Image:
    rng = random.Random(seed)
    table = Image.new("RGB", (card.width + 160, card.height + 160), "#8a7f70")
    table.paste(card, (80, 80))
    return table.rotate(rng.uniform(-2.0, 2.0), fillcolor="#8a7f70", resample=Image.Resampling.BICUBIC).filter(
        ImageFilter.GaussianBlur(0.6)
    )


def id_card(policy: str) -> Image.Image:
    facts = CORE[policy]
    card = Image.new("RGB", (1100, 640), "#eef4fb")
    pen = ImageDraw.Draw(card)
    pen.text((60, 50), "STARR HEALTH INSURANCE", font=font(40), fill="#0b3b75")
    rows = [
        ("Member:", facts["memberName"]),
        ("Policy No:", policy),
        ("Plan:", PLAN_NAMES[facts["plan"]]),
        ("DOB:", facts["dateOfBirth"]),
        ("Sum insured:", f"Rs {facts['sumInsured']:,}"),
    ]
    for index, (label, value) in enumerate(rows):
        pen.text((60, 170 + index * 78), label, font=font(31), fill="#333")
        pen.text((380, 170 + index * 78), value, font=font(31), fill="#111")
    return card


def bill(
    hospital: str,
    number: str,
    patient: str,
    age: str,
    policy: str,
    admitted: str,
    discharged: str,
    room: str,
    lines: list[tuple[str, int]],
    total: int | None = None,
) -> Image.Image:
    rows = [
        (f"Bill No: {number}", ""),
        (f"Bill Date: {discharged}", ""),
        (f"Patient: {patient}", ""),
        (f"Age / Sex: {age}", ""),
        (f"Policy No: {policy}", ""),
    ]
    rows += [
        (f"Admitted: {admitted}", ""),
        (f"Discharged: {discharged}", ""),
        (f"Room: {room}", ""),
        ("-", ""),
        ("Particulars", "Amount (Rs)"),
    ]
    rows += [(name, f"{amount:,}.00") for name, amount in lines]
    rows += [("-", ""), ("TOTAL", f"{total or sum(amount for _, amount in lines):,}.00")]
    return draw([hospital, "FINAL BILL / INVOICE"], rows)


def discharge(
    hospital: str, patient: str, age: int, sex: str, admitted: str, discharged: str, diagnosis: str, procedure: str
) -> Image.Image:
    texts = [
        f"Name: {patient}",
        f"Age: {age} years",
        f"Sex: {sex}",
        f"Date of admission: {admitted}",
        f"Date of discharge: {discharged}",
        f"Diagnosis: {diagnosis}",
        f"Procedure: {procedure}",
        "Recovery uneventful. Review after 7 days.",
    ]
    return draw([hospital, "DISCHARGE SUMMARY"], [(text, "") for text in texts])


def save_pdf(pages: list[Image.Image], path: Path) -> None:
    pages[0].save(path, "PDF", resolution=150, save_all=True, append_images=pages[1:], quality=70)


def main() -> None:
    ROOT.mkdir(exist_ok=True)
    index = []

    def pack(name: str, policy: str, files: dict[str, list[Image.Image]], note: str, **expected: object) -> None:
        folder = ROOT / name
        folder.mkdir(exist_ok=True)
        for file_name, pages in files.items():
            if file_name.endswith(".pdf"):
                save_pdf(pages, folder / file_name)
            else:
                pages[0].save(folder / file_name, "JPEG", quality=72)
        index.append({"claim_id": name, "policy_number": policy, "files": list(files), "note": note, "expected": expected})

    # Room 8,000 against a 4,000 limit: linked charges at 50%.
    room = [
        ("Room rent", 24000),
        ("Nursing charges", 2400),
        ("Doctor visit charges", 3600),
        ("Pharmacy", 6200),
        ("Diagnostics", 3100),
        ("Toiletries", 400),
    ]
    first = bill(
        "Meridian Care Hospital",
        "MER/2026/40127",
        "Rohit Kelkar",
        "47/M",
        "DEMO0001",
        "2026-11-10",
        "2026-11-13",
        "Single room @ Rs 8,000/day x 3",
        room,
    )
    summary = discharge(
        "Meridian Care Hospital", "Rohit Kelkar", 47, "M", "2026-11-10", "2026-11-13", "Dengue fever (A90)", "Medical management"
    )
    pack("DEMO-ROOM-RENT", "DEMO0001", {"claim_pack.pdf": [scan(first, 1), scan(summary, 2)], "IMG_member_card.jpg": [photo(id_card("DEMO0001"), 3)]}, "Room above the limit, everything in one PDF", decision="partial", payable_amount=24300, fraud_flags=[])  # fmt: skip

    # Cataract cap 30,000, then 20% co-pay.
    eye = [
        ("Room rent", 3000),
        ("Surgeon fees", 30000),
        ("OT charges", 12000),
        ("Implants", 22000),
        ("Pharmacy", 3500),
        ("Attendant charges", 600),
    ]
    pack(
        "DEMO-CATARACT",
        "DEMO0002",
        {
            "bill.pdf": [
                scan(
                    bill(
                        "Netra Eye Institute",
                        "NET/2026/51833",
                        "Sudha Varma",
                        "72/F",
                        "DEMO0002",
                        "2026-11-18",
                        "2026-11-19",
                        "Single room @ Rs 3,000/day x 1",
                        eye,
                    ),
                    4,
                )
            ],
            "discharge.pdf": [
                scan(
                    discharge(
                        "Netra Eye Institute",
                        "Sudha Varma",
                        72,
                        "F",
                        "2026-11-18",
                        "2026-11-19",
                        "Cataract (H25.9)",
                        "Phacoemulsification with IOL",
                    ),
                    5,
                )
            ],
            "IMG_member_card.jpg": [photo(id_card("DEMO0002"), 6)],
        },
        "Sub-limit and then co-pay",
        decision="partial",
        payable_amount=24000,
        fraud_flags=[],
    )

    # Printed total raised by 15,000 and a different first name on the discharge summary.
    fever = [("Room rent", 10000), ("Nursing charges", 1600), ("Doctor visit charges", 2400), ("Pharmacy", 5400), ("Diagnostics", 4100)]
    pack(
        "DEMO-TAMPERED",
        "DEMO0003",
        {
            "bill.pdf": [
                scan(
                    bill(
                        "Harbour General Hospital",
                        "HAR/2026/20984",
                        "Farhan Qureshi",
                        "38/M",
                        "DEMO0003",
                        "2026-10-21",
                        "2026-10-23",
                        "Single room @ Rs 5,000/day x 2",
                        fever,
                        38500,
                    ),
                    7,
                )
            ],
            "discharge.pdf": [
                scan(
                    discharge(
                        "Harbour General Hospital",
                        "Imran Qureshi",
                        38,
                        "M",
                        "2026-10-21",
                        "2026-10-23",
                        "Typhoid fever (A01.0)",
                        "Medical management",
                    ),
                    8,
                )
            ],
            "IMG_member_card.jpg": [photo(id_card("DEMO0003"), 9)],
        },
        "Raised total and a second person on the discharge summary",
        decision="query",
        payable_amount=23500,
        fraud_flags=["total_mismatch", "name_age_mismatch"],
    )

    # Hindi discharge summary and bill.
    hindi_bill = [
        ("मरीज का नाम: गीता शर्मा", ""),
        ("बिल संख्या: SAN/2026/33071", ""),
        ("आयु: 45 वर्ष", ""),
        ("भर्ती दिनांक: 05/11/2026", ""),
        ("छुट्टी दिनांक: 08/11/2026", ""),
        ("कमरा: Rs 4,000/day x 3", ""),
        ("-", ""),
        ("विवरण", "Amount (Rs)"),
    ]
    hindi_bill += [
        ("कमरा किराया", "12,000.00"),
        ("नर्सिंग शुल्क", "2,400.00"),
        ("डॉक्टर शुल्क", "3,600.00"),
        ("दवाइयां", "5,200.00"),
        ("जांच शुल्क", "2,800.00"),
        ("-", ""),
        ("कुल राशि", "26,000.00"),
    ]
    hindi_summary = [
        ("मरीज का नाम: गीता शर्मा", ""),
        ("आयु: 45 वर्ष", ""),
        ("भर्ती की तिथि: 05/11/2026", ""),
        ("छुट्टी की तिथि: 08/11/2026", ""),
        ("निदान: डेंगू बुखार", ""),
    ]
    pack(
        "DEMO-HINDI",
        "DEMO0004",
        {
            "bill_hindi.pdf": [scan(draw(["संजीवनी अस्पताल", "अंतिम बिल"], hindi_bill, True), 10)],
            "discharge_hindi.jpg": [scan(draw(["संजीवनी अस्पताल", "डिस्चार्ज सारांश"], hindi_summary, True), 11)],
            "IMG_member_card.jpg": [photo(id_card("DEMO0004"), 12)],
        },
        "Bill and discharge summary in Hindi",
        decision="approve",
        payable_amount=26000,
        fraud_flags=[],
    )

    # Hernia repair within 24 months of the first policy.
    hernia = [("Room rent", 10000), ("Surgeon fees", 25000), ("OT charges", 9000), ("Pharmacy", 4000)]
    pack(
        "DEMO-WAITING",
        "DEMO0005",
        {
            "bill.pdf": [
                scan(
                    bill(
                        "Meridian Care Hospital",
                        "MER/2026/40555",
                        "Meher Contractor",
                        "34/F",
                        "DEMO0005",
                        "2026-11-25",
                        "2026-11-27",
                        "Single room @ Rs 5,000/day x 2",
                        hernia,
                    ),
                    13,
                )
            ],
            "discharge.pdf": [
                scan(
                    discharge(
                        "Meridian Care Hospital",
                        "Meher Contractor",
                        34,
                        "F",
                        "2026-11-25",
                        "2026-11-27",
                        "Inguinal hernia (K40.9)",
                        "Hernioplasty",
                    ),
                    14,
                )
            ],
            "IMG_member_card.jpg": [photo(id_card("DEMO0005"), 15)],
        },
        "Specific waiting period",
        decision="reject",
        payable_amount=0,
        fraud_flags=[],
    )
    (ROOT / "index.json").write_text(json.dumps({"claims": index, "core": CORE}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(index)} packs to {ROOT}")


if __name__ == "__main__":
    main()
