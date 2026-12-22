from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

INDIAN_CITIES = [
    "Mumbai",
    "Pune",
    "Bengaluru",
    "Hyderabad",
    "Delhi",
    "Chennai",
    "Ahmedabad",
    "Jaipur",
    "Surat",
    "Kochi",
]

FOREIGN_VPN_NODES = [
    ("Frankfurt", "DE", "AS24940"),
    ("Bucharest", "RO", "AS9009"),
    ("Amsterdam", "NL", "AS60781"),
    ("Singapore", "SG", "AS13335"),
    ("Moscow", "RU", "AS49505"),
    ("Sofia", "BG", "AS43350"),
]

FIRST_NAMES = [
    "Aarav", "Rohan", "Priya", "Ananya", "Vikram", "Neha", "Siddharth", "Kavita",
    "Arjun", "Meera", "Karan", "Sneha", "Rahul", "Pooja", "Nikhil", "Divya",
    "Aditya", "Shreya", "Varun", "Isha", "Manish", "Ritu", "Suresh", "Tanvi",
    "Deepak", "Aishwarya", "Gaurav", "Nandini", "Harsh", "Simran", "Pranav", "Komal",
]

LAST_NAMES = [
    "Kulkarni", "Sharma", "Patel", "Verma", "Nair", "Deshmukh", "Iyer", "Reddy",
    "Joshi", "Singh", "Mehta", "Gupta", "Bhat", "Rao", "Chavan", "Kadam",
    "Malhotra", "Kapoor", "Menon", "Pawar", "Shah", "Sawant", "Mishra", "Bose",
]

BANKS = [
    "HDFC Bank",
    "ICICI Bank",
    "State Bank of India",
    "Axis Bank",
    "Kotak Mahindra Bank",
    "IndusInd Bank",
    "Yes Bank",
    "Bank of Baroda",
]

OS_LIST = ["Android 14", "Android 15", "iOS 18", "macOS 15", "Windows 11"]
BROWSERS = ["Mobile App", "Chrome 131", "Safari 18", "Firefox 133", "Edge 131"]
CHANNELS = ["IMPS", "UPI", "NEFT", "RTGS"]


@dataclass
class SyntheticDataset:
    """Container for all generated synthetic CyberMule X tables."""

    users: pd.DataFrame
    accounts: pd.DataFrame
    devices: pd.DataFrame
    ips: pd.DataFrame
    logins: pd.DataFrame
    account_changes: pd.DataFrame
    beneficiaries: pd.DataFrame
    transactions: pd.DataFrame
    case_seeds: pd.DataFrame

    def as_dict(self) -> Dict[str, pd.DataFrame]:
        return {
            "users": self.users,
            "accounts": self.accounts,
            "devices": self.devices,
            "ips": self.ips,
            "logins": self.logins,
            "account_changes": self.account_changes,
            "beneficiaries": self.beneficiaries,
            "transactions": self.transactions,
            "case_seeds": self.case_seeds,
        }

    def save_csvs(self, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name, df in self.as_dict().items():
            df.to_csv(output_dir / f"{name}.csv", index=False)


def _rand_ip(rng: np.random.Generator, public_prefix: Tuple[int, int]) -> str:
    return f"{public_prefix[0]}.{public_prefix[1]}.{int(rng.integers(1, 254))}.{int(rng.integers(2, 254))}"


def _sample_normal_hour(rng: np.random.Generator, is_night_owl: bool) -> int:
    if is_night_owl and rng.random() < 0.35:
        return int(rng.choice([0, 1, 2, 3, 22, 23]))
    # Most users log in during daytime (08:00-22:00), small noise tail
    if rng.random() < 0.06:
        return int(rng.choice([0, 1, 2, 3, 4, 5, 23]))
    return int(rng.integers(7, 23))


def generate_synthetic_data(seed: int = 42, save_dir: Path | None = None) -> SyntheticDataset:
    """Generate a reproducible, noisy synthetic banking & cyber dataset.

    Includes:
    - Normal customers (including noisy frequent travelers, night owls, and
      high-turnover small-business accounts so normal vs mule/attack classes
      are NOT trivially separable).
    - Multiple Account Takeover -> Unauthorized Transfer -> Mule Network chains.
    - Hard borderline mules (lower volume / slower forwarding) for realistic ML eval.
    - Required demo case CMX-1024 on account ACC-091, Rs 1,85,000,
      03:17 unusual login -> 03:28 funds split to mule accounts.
    """
    if not isinstance(seed, int) or seed < 0:
        raise ValueError(f"seed must be a non-negative integer, got {seed!r}")

    rng = np.random.default_rng(seed)
    base_end = datetime(2026, 12, 18, 23, 59, 0)
    base_start = base_end - timedelta(days=45)

    users_rows: List[dict] = []
    accounts_rows: List[dict] = []
    devices_rows: List[dict] = []
    ips_map: Dict[str, dict] = {}
    logins_rows: List[dict] = []
    changes_rows: List[dict] = []
    ben_rows: List[dict] = []
    tx_rows: List[dict] = []
    case_seed_rows: List[dict] = []

    def ensure_ip(
        ip: str,
        city: str,
        country: str,
        asn: str,
        is_vpn: bool,
        reputation: float,
    ) -> str:
        if ip not in ips_map:
            ips_map[ip] = {
                "ip_address": ip,
                "city": city,
                "country": country,
                "asn": asn,
                "is_vpn_or_proxy": bool(is_vpn),
                "ip_reputation_score": round(float(np.clip(reputation, 0.0, 1.0)), 3),
            }
        return ip

    # Counters for IDs
    dev_counter = 1
    login_counter = 1
    change_counter = 1
    ben_counter = 1
    tx_counter = 1

    def next_dev() -> str:
        nonlocal dev_counter
        val = f"DEV-{dev_counter:04d}"
        dev_counter += 1
        return val

    def next_login() -> str:
        nonlocal login_counter
        val = f"LGN-{login_counter:05d}"
        login_counter += 1
        return val

    def next_change() -> str:
        nonlocal change_counter
        val = f"CHG-{change_counter:04d}"
        change_counter += 1
        return val

    def next_ben() -> str:
        nonlocal ben_counter
        val = f"BEN-{ben_counter:04d}"
        ben_counter += 1
        return val

    def next_tx() -> str:
        nonlocal tx_counter
        val = f"TXN-{tx_counter:05d}"
        tx_counter += 1
        return val

    # 1. Create 140 customer users + primary normal accounts (ACC-001 .. ACC-140)
    #    ACC-091 is explicitly reserved for demo case CMX-1024.
    n_customers = 140
    customer_home_ip: Dict[str, str] = {}
    customer_primary_dev: Dict[str, str] = {}
    business_like_accounts: set[str] = set()
    traveler_users: set[str] = set()

    for i in range(1, n_customers + 1):
        user_id = f"USR-{i:03d}"
        acc_id = f"ACC-{i:03d}"
        if i == 91:
            full_name = "Rohan Kulkarni"
            email = "rohan.kulkarni@example.in"
            home_city = "Mumbai"
            kyc_tier = "FULL"
            acc_age = 1140
            acc_type = "SAVINGS"
            avg_tx_amt = 8200.0
            balance = 248500.0
        else:
            fname = FIRST_NAMES[(i * 7 + int(rng.integers(0, 5))) % len(FIRST_NAMES)]
            lname = LAST_NAMES[(i * 11 + int(rng.integers(0, 5))) % len(LAST_NAMES)]
            full_name = f"{fname} {lname}"
            email = f"{fname.lower()}.{lname.lower()}{i}@example.in"
            home_city = str(INDIAN_CITIES[int(rng.integers(0, len(INDIAN_CITIES)))])
            kyc_tier = str(rng.choice(["FULL", "FULL", "FULL", "MEDIUM"]))
            acc_age = int(rng.integers(90, 2200))
            is_biz = bool(rng.random() < 0.14)  # High-velocity normal business noise
            if is_biz:
                business_like_accounts.add(acc_id)
                acc_type = "CURRENT"
                avg_tx_amt = float(rng.uniform(14000, 62000))
                balance = float(rng.uniform(120000, 950000))
            else:
                acc_type = str(rng.choice(["SAVINGS", "SAVINGS", "SALARY"]))
                avg_tx_amt = float(rng.uniform(1800, 21000))
                balance = float(rng.uniform(18000, 380000))
            if rng.random() < 0.18:
                traveler_users.add(user_id)

        users_rows.append(
            {
                "user_id": user_id,
                "full_name": full_name,
                "email": email,
                "home_city": home_city,
                "home_country": "IN",
                "kyc_tier": kyc_tier,
                "account_age_days": acc_age,
                "is_compromised_seed": False,
            }
        )

        opened_dt = base_end - timedelta(days=acc_age)
        accounts_rows.append(
            {
                "account_id": acc_id,
                "user_id": user_id,
                "account_type": acc_type,
                "opened_date": opened_dt,
                "home_city": home_city,
                "avg_monthly_tx": float(rng.uniform(18, 48)) if acc_id in business_like_accounts else float(rng.uniform(5, 20)),
                "avg_tx_amount": round(avg_tx_amt, 2),
                "balance": round(balance, 2),
                "is_mule_label": False,
                "is_victim_label": False,
                "mule_network_id": None,
                "status": "ACTIVE",
            }
        )

        # Trusted primary device
        dev_id = next_dev()
        devices_rows.append(
            {
                "device_id": dev_id,
                "user_id": user_id,
                "device_fingerprint": f"fp-{seed}-{i:03d}-primary",
                "os": "macOS 15" if i == 91 else str(rng.choice(OS_LIST)),
                "browser": "Mobile App" if i == 91 else str(rng.choice(BROWSERS)),
                "is_trusted": True,
                "is_attacker_device": False,
                "first_seen_at": opened_dt,
            }
        )
        customer_primary_dev[user_id] = dev_id

        # Home ISP IP
        home_ip = _rand_ip(rng, (49, int(rng.integers(32, 47))))
        ensure_ip(home_ip, home_city, "IN", "AS55836", False, float(rng.uniform(0.02, 0.14)))
        customer_home_ip[user_id] = home_ip

    # 2. Create 60 mule accounts across 8 distinct mule networks (ACC-M001..M055, ACC-M901..M905 for CMX-1024)
    #    First 5 networks are standard rapid-layering rings; networks 6-8 include noisier/slower mules.
    mule_accounts: List[str] = []
    mule_network_map: Dict[str, List[str]] = {}
    mule_owner_map: Dict[str, str] = {}

    def create_mule_account(acc_id: str, net_id: str, city: str, age_days: int, stealth: bool = False) -> None:
        m_uid = f"USR-{acc_id.replace('ACC-', '')}"
        fname = FIRST_NAMES[int(rng.integers(0, len(FIRST_NAMES)))]
        lname = LAST_NAMES[int(rng.integers(0, len(LAST_NAMES)))]
        users_rows.append(
            {
                "user_id": m_uid,
                "full_name": f"{fname} {lname}",
                "email": f"{m_uid.lower()}@example.in",
                "home_city": city,
                "home_country": "IN",
                "kyc_tier": "FULL" if stealth else str(rng.choice(["BASIC", "MEDIUM", "FULL"])),
                "account_age_days": age_days,
                "is_compromised_seed": False,
            }
        )
        opened_dt = base_end - timedelta(days=age_days)
        accounts_rows.append(
            {
                "account_id": acc_id,
                "user_id": m_uid,
                "account_type": "CURRENT" if stealth else str(rng.choice(["SAVINGS", "CURRENT"])),
                "opened_date": opened_dt,
                "home_city": city,
                "avg_monthly_tx": float(rng.uniform(8, 22)) if stealth else float(rng.uniform(2, 10)),
                "avg_tx_amount": round(float(rng.uniform(12000, 48000)), 2),
                "balance": round(float(rng.uniform(1500, 22000)), 2),
                "is_mule_label": True,
                "is_victim_label": False,
                "mule_network_id": net_id,
                "status": "ACTIVE",
            }
        )
        m_dev = next_dev()
        devices_rows.append(
            {
                "device_id": m_dev,
                "user_id": m_uid,
                "device_fingerprint": f"fp-{seed}-{acc_id}",
                "os": str(rng.choice(["Android 14", "Android 15", "Windows 11"])),
                "browser": str(rng.choice(["Mobile App", "Chrome 131"])),
                "is_trusted": False if not stealth else True,
                "is_attacker_device": False,
                "first_seen_at": opened_dt,
            }
        )
        mule_accounts.append(acc_id)
        mule_network_map.setdefault(net_id, []).append(acc_id)
        mule_owner_map[acc_id] = m_uid

    # Create background mule networks MNET-01 .. MNET-08 (52 accounts)
    net_sizes = [7, 7, 6, 7, 6, 7, 6, 6]
    m_idx = 1
    for n_i, size in enumerate(net_sizes, start=1):
        net_id = f"MNET-{n_i:02d}"
        stealth_net = n_i >= 6  # Stealthier mules create realistic ML overlap
        city = str(INDIAN_CITIES[int(rng.integers(0, len(INDIAN_CITIES)))])
        for _ in range(size):
            acc_id = f"ACC-M{m_idx:03d}"
            m_idx += 1
            age = int(rng.integers(140, 620)) if stealth_net else int(rng.integers(15, 210))
            create_mule_account(acc_id, net_id, city, age, stealth=stealth_net)

    # Create dedicated mule network for CMX-1024 (MNET-1024: 5 accounts)
    for m_code, city, age in [
        ("ACC-M901", "Surat", 38),
        ("ACC-M902", "Ahmedabad", 52),
        ("ACC-M903", "Jaipur", 29),
        ("ACC-M904", "Kolkata", 44),
        ("ACC-M905", "Delhi", 61),
    ]:
        create_mule_account(m_code, "MNET-1024", city, age, stealth=False)

    # 3. Also create 25 normal merchant / utility accounts (ACC-B001..B025) so normal tx have realistic fan-in
    merchant_accounts: List[str] = []
    for j in range(1, 26):
        acc_id = f"ACC-B{j:03d}"
        u_id = f"USR-B{j:03d}"
        city = str(INDIAN_CITIES[j % len(INDIAN_CITIES)])
        users_rows.append(
            {
                "user_id": u_id,
                "full_name": f"Merchant Desk {j:02d}",
                "email": f"merchant{j:02d}@example.in",
                "home_city": city,
                "home_country": "IN",
                "kyc_tier": "FULL",
                "account_age_days": int(rng.integers(400, 1900)),
                "is_compromised_seed": False,
            }
        )
        accounts_rows.append(
            {
                "account_id": acc_id,
                "user_id": u_id,
                "account_type": "CURRENT",
                "opened_date": base_end - timedelta(days=int(rng.integers(400, 1900))),
                "home_city": city,
                "avg_monthly_tx": float(rng.uniform(40, 120)),
                "avg_tx_amount": round(float(rng.uniform(800, 12000)), 2),
                "balance": round(float(rng.uniform(85000, 620000)), 2),
                "is_mule_label": False,
                "is_victim_label": False,
                "mule_network_id": None,
                "status": "ACTIVE",
            }
        )
        merchant_accounts.append(acc_id)

    normal_acc_ids = [f"ACC-{i:03d}" for i in range(1, n_customers + 1)]
    user_lookup = {u["user_id"]: u for u in users_rows}
    acc_lookup = {a["account_id"]: a for a in accounts_rows}

    # 4. Generate normal historical logins & transactions for all 140 customer accounts
    for acc_id in normal_acc_ids:
        acc = acc_lookup[acc_id]
        u_id = acc["user_id"]
        user = user_lookup[u_id]
        home_city = user["home_city"]
        home_ip = customer_home_ip[u_id]
        primary_dev = customer_primary_dev[u_id]
        is_traveler = u_id in traveler_users
        is_night_owl = bool(rng.random() < 0.14) and acc_id != "ACC-091"

        # 8-13 baseline logins per user
        n_logins = int(rng.integers(8, 14))
        for _ in range(n_logins):
            day_offset = int(rng.integers(1, 42))
            hour = _sample_normal_hour(rng, is_night_owl)
            if acc_id == "ACC-091":
                hour = int(rng.integers(9, 21))
            minute = int(rng.integers(0, 60))
            ts = base_end - timedelta(days=day_offset, hours=int(rng.integers(0, 2)))
            ts = ts.replace(hour=hour, minute=minute, second=int(rng.integers(0, 59)))

            # Add realistic noise: occasional traveler VPN/new device/other city logins
            noisy_travel = is_traveler and rng.random() < 0.22
            noisy_new_dev = is_traveler and rng.random() < 0.10
            if noisy_travel:
                loc_city = str(rng.choice([c for c in INDIAN_CITIES if c != home_city]))
                ip_addr = _rand_ip(rng, (103, int(rng.integers(20, 99))))
                is_vpn = bool(rng.random() < 0.30)
                ensure_ip(ip_addr, loc_city, "IN", "AS9498", is_vpn, float(rng.uniform(0.18, 0.48)))
                is_unk_ip = True
                is_unusual_loc = True
            else:
                loc_city = home_city
                ip_addr = home_ip
                is_unk_ip = False
                is_unusual_loc = False

            used_dev = primary_dev
            if noisy_new_dev:
                used_dev = next_dev()
                devices_rows.append(
                    {
                        "device_id": used_dev,
                        "user_id": u_id,
                        "device_fingerprint": f"fp-travel-{used_dev}",
                        "os": str(rng.choice(OS_LIST)),
                        "browser": str(rng.choice(BROWSERS)),
                        "is_trusted": True,
                        "is_attacker_device": False,
                        "first_seen_at": ts,
                    }
                )

            failed_before = int(rng.choice([0, 0, 0, 0, 1, 2])) if noisy_travel else int(rng.choice([0, 0, 0, 0, 0, 1]))
            logins_rows.append(
                {
                    "login_id": next_login(),
                    "user_id": u_id,
                    "account_id": acc_id,
                    "device_id": used_dev,
                    "ip_address": ip_addr,
                    "timestamp": ts,
                    "location_city": loc_city,
                    "location_country": "IN",
                    "login_hour": hour,
                    "is_new_device": bool(noisy_new_dev),
                    "is_unknown_ip": bool(is_unk_ip),
                    "is_unusual_location": bool(is_unusual_loc),
                    "auth_result": "SUCCESS",
                    "mfa_used": bool(rng.random() > 0.08),
                    "failed_attempts_before": failed_before,
                    "is_attack_label": False,
                    "case_id": None,
                }
            )

        # Normal transactions: peers + merchants
        n_tx = int(rng.integers(14, 28)) if acc_id in business_like_accounts else int(rng.integers(6, 13))
        for _ in range(n_tx):
            day_offset = int(rng.integers(1, 43))
            ts = base_start + timedelta(days=int(44 - day_offset), hours=int(rng.integers(8, 22)), minutes=int(rng.integers(0, 59)))
            if rng.random() < 0.45:
                receiver = str(rng.choice(merchant_accounts))
            else:
                receiver = str(rng.choice(normal_acc_ids))
                if receiver == acc_id:
                    receiver = merchant_accounts[0]

            amt = float(max(250.0, rng.normal(acc["avg_tx_amount"], acc["avg_tx_amount"] * 0.42)))
            # Occasional legitimate big purchase creates realistic amount overlap
            if rng.random() < 0.05 and acc_id != "ACC-091":
                amt *= float(rng.uniform(2.5, 4.5))
            tx_rows.append(
                {
                    "tx_id": next_tx(),
                    "sender_account_id": acc_id,
                    "receiver_account_id": receiver,
                    "beneficiary_id": None,
                    "amount": round(amt, 2),
                    "currency": "INR",
                    "timestamp": ts,
                    "channel": str(rng.choice(CHANNELS)),
                    "device_id": primary_dev,
                    "ip_address": home_ip,
                    "is_unauthorized": False,
                    "is_mule_hop": False,
                    "is_circular": False,
                    "hop_number": 0,
                    "case_id": None,
                }
            )

    # Give high-turnover normal business accounts rapid inbound->outbound pass-through noise
    # so mule detection doesn't trivially separate solely on in/out ratio or velocity.
    for biz_acc in sorted(business_like_accounts):
        for _ in range(int(rng.integers(5, 10))):
            payer = str(rng.choice(normal_acc_ids))
            if payer == biz_acc:
                continue
            supplier = str(rng.choice(merchant_accounts))
            t_in = base_start + timedelta(days=int(rng.integers(2, 41)), hours=int(rng.integers(9, 19)), minutes=int(rng.integers(0, 50)))
            amt_in = round(float(rng.uniform(12000, 68000)), 2)
            tx_rows.append(
                {
                    "tx_id": next_tx(),
                    "sender_account_id": payer,
                    "receiver_account_id": biz_acc,
                    "beneficiary_id": None,
                    "amount": amt_in,
                    "currency": "INR",
                    "timestamp": t_in,
                    "channel": str(rng.choice(["IMPS", "NEFT", "UPI"])),
                    "device_id": None,
                    "ip_address": None,
                    "is_unauthorized": False,
                    "is_mule_hop": False,
                    "is_circular": False,
                    "hop_number": 0,
                    "case_id": None,
                }
            )
            # Rapid supplier payout (sometimes within 10-45 minutes, like a real distributor!)
            if rng.random() < 0.72:
                t_out = t_in + timedelta(minutes=int(rng.integers(12, 180)))
                tx_rows.append(
                    {
                        "tx_id": next_tx(),
                        "sender_account_id": biz_acc,
                        "receiver_account_id": supplier,
                        "beneficiary_id": None,
                        "amount": round(amt_in * float(rng.uniform(0.70, 0.96)), 2),
                        "currency": "INR",
                        "timestamp": t_out,
                        "channel": str(rng.choice(["IMPS", "NEFT"])),
                        "device_id": customer_primary_dev[acc_lookup[biz_acc]["user_id"]],
                        "ip_address": customer_home_ip[acc_lookup[biz_acc]["user_id"]],
                        "is_unauthorized": False,
                        "is_mule_hop": False,
                        "is_circular": False,
                        "hop_number": 0,
                        "case_id": None,
                    }
                )

    # 5. Generate subtle background legitimate noise on stealth mules (mixes normal & mule traffic)
    for net_idx in range(6, 9):
        net_id = f"MNET-{net_idx:02d}"
        for m_acc in mule_network_map[net_id]:
            for _ in range(int(rng.integers(4, 8))):
                t_bg = base_start + timedelta(days=int(rng.integers(2, 38)), hours=int(rng.integers(9, 20)), minutes=int(rng.integers(0, 55)))
                tx_rows.append(
                    {
                        "tx_id": next_tx(),
                        "sender_account_id": m_acc,
                        "receiver_account_id": str(rng.choice(merchant_accounts)),
                        "beneficiary_id": None,
                        "amount": round(float(rng.uniform(900, 6500)), 2),
                        "currency": "INR",
                        "timestamp": t_bg,
                        "channel": "UPI",
                        "device_id": None,
                        "ip_address": None,
                        "is_unauthorized": False,
                        "is_mule_hop": False,
                        "is_circular": False,
                        "hop_number": 0,
                        "case_id": None,
                    }
                )

    # 6. Build 24 synthetic Account Takeover -> Unauthorized Transfer -> Mule Network attack cases
    #    (plus 4 low/medium-risk false-alarm/verification cases for realistic 5-tier risk spread).
    available_victims = [
        f"ACC-{i:03d}" for i in range(1, 130) if i != 91 and f"ACC-{i:03d}" not in business_like_accounts
    ]
    rng.shuffle(available_victims)
    victim_pool = available_victims[:24]
    review_pool = available_victims[24:32]

    case_num = 1001
    for idx, vic_acc in enumerate(victim_pool):
        case_id = f"CMX-{case_num}"
        case_num += 1
        if case_id == "CMX-1024":
            case_id = "CMX-1025"
            case_num = 1026

        vic_uid = acc_lookup[vic_acc]["user_id"]
        user_lookup[vic_uid]["is_compromised_seed"] = True
        acc_lookup[vic_acc]["is_victim_label"] = True

        net_id = f"MNET-{(idx % 8) + 1:02d}"
        net_accounts = list(mule_network_map[net_id])
        rng.shuffle(net_accounts)
        layer1 = net_accounts[: min(3, max(2, int(rng.integers(2, 4))))]
        layer2 = net_accounts[len(layer1) : len(layer1) + 2]
        if not layer2:
            layer2 = [net_accounts[-1]]

        # Vary severity: some attacks are caught early (moderate amounts), some are critical full ATO
        is_stealth_attack = idx >= 16
        day_offset = int(rng.integers(0, 18))
        attack_day = base_end - timedelta(days=day_offset)
        login_hour = int(rng.choice([1, 2, 3, 4, 23])) if not is_stealth_attack else int(rng.choice([2, 3, 19, 21, 22]))
        login_ts = attack_day.replace(hour=login_hour, minute=int(rng.integers(5, 42)), second=0)

        # Attacker device & IP
        atk_dev = next_dev()
        devices_rows.append(
            {
                "device_id": atk_dev,
                "user_id": vic_uid,
                "device_fingerprint": f"fp-atk-{case_id.lower()}",
                "os": str(rng.choice(["Windows 11", "Linux Desktop", "Android 14"])),
                "browser": str(rng.choice(["Chrome 131", "Firefox 133", "Tor Browser"])),
                "is_trusted": False,
                "is_attacker_device": True,
                "first_seen_at": login_ts,
            }
        )

        if is_stealth_attack and rng.random() < 0.55:
            atk_city = str(rng.choice([c for c in INDIAN_CITIES if c != user_lookup[vic_uid]["home_city"]]))
            atk_country, atk_asn, is_vpn, rep = "IN", "AS24560", bool(rng.random() < 0.5), float(rng.uniform(0.35, 0.65))
            atk_ip = _rand_ip(rng, (106, int(rng.integers(190, 230))))
        else:
            atk_city, atk_country, atk_asn = FOREIGN_VPN_NODES[int(rng.integers(0, len(FOREIGN_VPN_NODES)))]
            is_vpn = True
            rep = float(rng.uniform(0.72, 0.96))
            atk_ip = _rand_ip(rng, (185, int(rng.integers(190, 245))))
        ensure_ip(atk_ip, atk_city, atk_country, atk_asn, is_vpn, rep)

        lgn_id = next_login()
        logins_rows.append(
            {
                "login_id": lgn_id,
                "user_id": vic_uid,
                "account_id": vic_acc,
                "device_id": atk_dev,
                "ip_address": atk_ip,
                "timestamp": login_ts,
                "location_city": atk_city,
                "location_country": atk_country,
                "login_hour": login_ts.hour,
                "is_new_device": True,
                "is_unknown_ip": True,
                "is_unusual_location": True,
                "auth_result": "SUCCESS",
                "mfa_used": bool(is_stealth_attack and rng.random() < 0.35),
                "failed_attempts_before": int(rng.integers(1, 5)) if not is_stealth_attack else int(rng.integers(0, 2)),
                "is_attack_label": True,
                "case_id": case_id,
            }
        )

        # Account takeover change (phone/email/OTP)
        chg_ts = login_ts + timedelta(minutes=int(rng.integers(2, 5)))
        changes_rows.append(
            {
                "change_id": next_change(),
                "user_id": vic_uid,
                "account_id": vic_acc,
                "login_id": lgn_id,
                "timestamp": chg_ts,
                "change_type": str(rng.choice(["ALERT_CHANNEL_DISABLED", "PHONE_CHANGED", "EMAIL_CHANGED", "TRANSFER_LIMIT_RAISED"])),
                "old_value": "PRIMARY_ACTIVE",
                "new_value": "MODIFIED_UNVERIFIED",
                "case_id": case_id,
            }
        )

        total_amt = float(rng.uniform(42000, 115000)) if is_stealth_attack else float(rng.uniform(85000, 320000))
        weights = rng.dirichlet(np.ones(len(layer1)) * 2.0)
        tx_base_ts = chg_ts + timedelta(minutes=2)

        for k, m_acc in enumerate(layer1):
            split_amt = round(total_amt * float(weights[k]), 2)
            b_id = next_ben()
            b_ts = tx_base_ts + timedelta(minutes=k)
            ben_rows.append(
                {
                    "beneficiary_id": b_id,
                    "owner_account_id": vic_acc,
                    "target_account_id": m_acc,
                    "beneficiary_name": user_lookup[mule_owner_map[m_acc]]["full_name"],
                    "bank_name": str(rng.choice(BANKS)),
                    "added_at": b_ts,
                    "is_newly_added": True,
                    "is_mule_linked": True,
                    "case_id": case_id,
                }
            )
            t1_ts = b_ts + timedelta(minutes=int(rng.integers(1, 3)))
            tx_rows.append(
                {
                    "tx_id": next_tx(),
                    "sender_account_id": vic_acc,
                    "receiver_account_id": m_acc,
                    "beneficiary_id": b_id,
                    "amount": split_amt,
                    "currency": "INR",
                    "timestamp": t1_ts,
                    "channel": str(rng.choice(["IMPS", "UPI", "NEFT"])),
                    "device_id": atk_dev,
                    "ip_address": atk_ip,
                    "is_unauthorized": True,
                    "is_mule_hop": True,
                    "is_circular": False,
                    "hop_number": 1,
                    "case_id": case_id,
                }
            )

            # Layer-2 mule forwarding (rapid for normal attacks, slower for stealth attacks)
            fwd_delay = int(rng.integers(45, 240)) if is_stealth_attack else int(rng.integers(2, 11))
            t2_ts = t1_ts + timedelta(minutes=fwd_delay)
            dst_l2 = layer2[k % len(layer2)]
            if dst_l2 != m_acc:
                tx_rows.append(
                    {
                        "tx_id": next_tx(),
                        "sender_account_id": m_acc,
                        "receiver_account_id": dst_l2,
                        "beneficiary_id": None,
                        "amount": round(split_amt * float(rng.uniform(0.84, 0.96)), 2),
                        "currency": "INR",
                        "timestamp": t2_ts,
                        "channel": str(rng.choice(["IMPS", "UPI"])),
                        "device_id": None,
                        "ip_address": None,
                        "is_unauthorized": False,
                        "is_mule_hop": True,
                        "is_circular": False,
                        "hop_number": 2,
                        "case_id": case_id,
                    }
                )

        # Circular transfer bounce inside mule network on non-stealth attacks (and half of stealth)
        if (not is_stealth_attack or rng.random() < 0.45) and len(layer2) >= 2:
            t_circ = tx_base_ts + timedelta(minutes=int(rng.integers(12, 26)))
            c_amt = round(total_amt * float(rng.uniform(0.18, 0.34)), 2)
            tx_rows.append(
                {
                    "tx_id": next_tx(),
                    "sender_account_id": layer2[0],
                    "receiver_account_id": layer2[1],
                    "beneficiary_id": None,
                    "amount": c_amt,
                    "currency": "INR",
                    "timestamp": t_circ,
                    "channel": "IMPS",
                    "device_id": None,
                    "ip_address": None,
                    "is_unauthorized": False,
                    "is_mule_hop": True,
                    "is_circular": True,
                    "hop_number": 3,
                    "case_id": case_id,
                }
            )
            tx_rows.append(
                {
                    "tx_id": next_tx(),
                    "sender_account_id": layer2[1],
                    "receiver_account_id": layer1[0],
                    "beneficiary_id": None,
                    "amount": round(c_amt * 0.95, 2),
                    "currency": "INR",
                    "timestamp": t_circ + timedelta(minutes=3),
                    "channel": "UPI",
                    "device_id": None,
                    "ip_address": None,
                    "is_unauthorized": False,
                    "is_mule_hop": True,
                    "is_circular": True,
                    "hop_number": 3,
                    "case_id": case_id,
                }
            )

        case_seed_rows.append(
            {
                "case_id": case_id,
                "title": f"ATO & Mule Split — {vic_acc}",
                "scenario": "Account Takeover -> Unauthorized Transfer -> Mule Network",
                "victim_user_id": vic_uid,
                "primary_account_id": vic_acc,
                "mule_network_id": net_id,
                "total_amount": round(total_amt, 2),
                "opened_at": login_ts,
                "is_demo_case": False,
                "is_true_attack": True,
            }
        )

    # 7. Generate 8 low/medium-risk review alerts (benign travel/large legit spend)
    #    so dashboard realistically shows all 5 risk tiers (Monitor, Verify, Step-up auth, Hold, Block+Investigate)
    for r_idx, rev_acc in enumerate(review_pool):
        case_id = f"CMX-{case_num}"
        case_num += 1
        rev_uid = acc_lookup[rev_acc]["user_id"]
        home_city = user_lookup[rev_uid]["home_city"]
        r_ts = (base_end - timedelta(days=int(rng.integers(1, 14)))).replace(
            hour=int(rng.choice([10, 14, 18, 22, 1])) if r_idx >= 4 else int(rng.choice([11, 15, 17])),
            minute=int(rng.integers(5, 55)),
            second=0,
        )
        is_stepup = r_idx >= 4
        if is_stepup:
            r_city = str(rng.choice([c for c in INDIAN_CITIES if c != home_city]))
            r_ip = _rand_ip(rng, (103, int(rng.integers(110, 180))))
            ensure_ip(r_ip, r_city, "IN", "AS9498", r_idx >= 6, float(rng.uniform(0.20, 0.45)))
            r_dev = next_dev()
            devices_rows.append(
                {
                    "device_id": r_dev,
                    "user_id": rev_uid,
                    "device_fingerprint": f"fp-rev-{case_id.lower()}",
                    "os": str(rng.choice(OS_LIST)),
                    "browser": str(rng.choice(BROWSERS)),
                    "is_trusted": False,
                    "is_attacker_device": False,
                    "first_seen_at": r_ts,
                }
            )
            r_amt = round(float(rng.uniform(35000, 78000)), 2)
        else:
            r_city = home_city
            r_ip = customer_home_ip[rev_uid]
            r_dev = customer_primary_dev[rev_uid]
            r_amt = round(float(rng.uniform(9500, 24000)), 2)

        logins_rows.append(
            {
                "login_id": next_login(),
                "user_id": rev_uid,
                "account_id": rev_acc,
                "device_id": r_dev,
                "ip_address": r_ip,
                "timestamp": r_ts,
                "location_city": r_city,
                "location_country": "IN",
                "login_hour": r_ts.hour,
                "is_new_device": bool(is_stepup),
                "is_unknown_ip": bool(is_stepup),
                "is_unusual_location": bool(is_stepup),
                "auth_result": "SUCCESS",
                "mfa_used": True,
                "failed_attempts_before": 1 if r_idx >= 6 else 0,
                "is_attack_label": False,
                "case_id": case_id,
            }
        )
        tx_rows.append(
            {
                "tx_id": next_tx(),
                "sender_account_id": rev_acc,
                "receiver_account_id": str(rng.choice(merchant_accounts)),
                "beneficiary_id": None,
                "amount": r_amt,
                "currency": "INR",
                "timestamp": r_ts + timedelta(minutes=8),
                "channel": "UPI" if r_amt < 50000 else "IMPS",
                "device_id": r_dev,
                "ip_address": r_ip,
                "is_unauthorized": False,
                "is_mule_hop": False,
                "is_circular": False,
                "hop_number": 0,
                "case_id": case_id,
            }
        )
        case_seed_rows.append(
            {
                "case_id": case_id,
                "title": f"Routine Alert Review — {rev_acc}" if not is_stepup else f"Unusual Travel Transfer — {rev_acc}",
                "scenario": "Account Takeover -> Unauthorized Transfer -> Mule Network",
                "victim_user_id": rev_uid,
                "primary_account_id": rev_acc,
                "mule_network_id": None,
                "total_amount": r_amt,
                "opened_at": r_ts,
                "is_demo_case": False,
                "is_true_attack": False,
            }
        )

    # 8. Build required DEMO CASE CMX-1024 exactly per prompt:
    #    Account: ACC-091, Rs 1,85,000, 03:17 unusual login -> 03:28 funds split to mule accounts
    demo_date = datetime(2026, 12, 18)
    demo_uid = "USR-091"
    demo_acc = "ACC-091"
    user_lookup[demo_uid]["is_compromised_seed"] = True
    acc_lookup[demo_acc]["is_victim_label"] = True

    demo_dev = "DEV-ATK-1024"
    demo_login_ts = demo_date.replace(hour=3, minute=17, second=0)
    devices_rows.append(
        {
            "device_id": demo_dev,
            "user_id": demo_uid,
            "device_fingerprint": "fp-unknown-linux-tor-1024",
            "os": "Linux Desktop",
            "browser": "Firefox 133",
            "is_trusted": False,
            "is_attacker_device": True,
            "first_seen_at": demo_login_ts,
        }
    )

    demo_ip = "185.220.101.47"
    ensure_ip(demo_ip, "Frankfurt", "DE", "AS24940", True, 0.94)

    demo_login_id = "LGN-1024"
    logins_rows.append(
        {
            "login_id": demo_login_id,
            "user_id": demo_uid,
            "account_id": demo_acc,
            "device_id": demo_dev,
            "ip_address": demo_ip,
            "timestamp": demo_login_ts,
            "location_city": "Frankfurt",
            "location_country": "DE",
            "login_hour": 3,
            "is_new_device": True,
            "is_unknown_ip": True,
            "is_unusual_location": True,
            "auth_result": "SUCCESS",
            "mfa_used": False,
            "failed_attempts_before": 4,
            "is_attack_label": True,
            "case_id": "CMX-1024",
        }
    )

    changes_rows.append(
        {
            "change_id": "CHG-1024-1",
            "user_id": demo_uid,
            "account_id": demo_acc,
            "login_id": demo_login_id,
            "timestamp": demo_date.replace(hour=3, minute=19, second=0),
            "change_type": "ALERT_CHANNEL_DISABLED",
            "old_value": "SMS_OTP + EMAIL_ALERTS",
            "new_value": "EMAIL_ONLY (ALERTS_MUTED)",
            "case_id": "CMX-1024",
        }
    )

    demo_mules = [
        ("BEN-1024-A", "ACC-M901", "Vikram Desai", "HDFC Bank", 75000.0, 21, 23, "IMPS"),
        ("BEN-1024-B", "ACC-M902", "Karan Bhatia", "ICICI Bank", 62000.0, 21, 25, "IMPS"),
        ("BEN-1024-C", "ACC-M903", "Neha Sawant", "Axis Bank", 48000.0, 22, 26, "UPI"),
    ]
    for b_id, m_acc, b_name, bank, amt, b_min, tx_min, ch in demo_mules:
        ben_rows.append(
            {
                "beneficiary_id": b_id,
                "owner_account_id": demo_acc,
                "target_account_id": m_acc,
                "beneficiary_name": b_name,
                "bank_name": bank,
                "added_at": demo_date.replace(hour=3, minute=b_min, second=0),
                "is_newly_added": True,
                "is_mule_linked": True,
                "case_id": "CMX-1024",
            }
        )
        tx_rows.append(
            {
                "tx_id": f"TXN-1024-{b_id[-1]}",
                "sender_account_id": demo_acc,
                "receiver_account_id": m_acc,
                "beneficiary_id": b_id,
                "amount": amt,
                "currency": "INR",
                "timestamp": demo_date.replace(hour=3, minute=tx_min, second=0),
                "channel": ch,
                "device_id": demo_dev,
                "ip_address": demo_ip,
                "is_unauthorized": True,
                "is_mule_hop": True,
                "is_circular": False,
                "hop_number": 1,
                "case_id": "CMX-1024",
            }
        )

    # 03:28 rapid split/layering to mule aggregators + circular hop back to ACC-M901
    demo_hops = [
        ("TXN-1024-H1", "ACC-M901", "ACC-M904", 71000.0, 27, 15, False, 2, "IMPS"),
        ("TXN-1024-H2", "ACC-M902", "ACC-M904", 58500.0, 27, 40, False, 2, "IMPS"),
        ("TXN-1024-H3", "ACC-M903", "ACC-M905", 45000.0, 28, 0, False, 2, "UPI"),
        ("TXN-1024-C1", "ACC-M904", "ACC-M905", 64000.0, 28, 12, True, 3, "IMPS"),
        ("TXN-1024-C2", "ACC-M905", "ACC-M901", 32000.0, 28, 35, True, 3, "UPI"),
    ]
    for tx_id, src, dst, amt, minute, sec, is_circ, hop, ch in demo_hops:
        tx_rows.append(
            {
                "tx_id": tx_id,
                "sender_account_id": src,
                "receiver_account_id": dst,
                "beneficiary_id": None,
                "amount": amt,
                "currency": "INR",
                "timestamp": demo_date.replace(hour=3, minute=minute, second=sec),
                "channel": ch,
                "device_id": None,
                "ip_address": None,
                "is_unauthorized": False,
                "is_mule_hop": True,
                "is_circular": is_circ,
                "hop_number": hop,
                "case_id": "CMX-1024",
            }
        )

    case_seed_rows.append(
        {
            "case_id": "CMX-1024",
            "title": "Demo ATO & Mule Split — ACC-091 (Rs 1,85,000)",
            "scenario": "Account Takeover -> Unauthorized Transfer -> Mule Network",
            "victim_user_id": demo_uid,
            "primary_account_id": demo_acc,
            "mule_network_id": "MNET-1024",
            "total_amount": 185000.0,
            "opened_at": demo_login_ts,
            "is_demo_case": True,
            "is_true_attack": True,
        }
    )

    dataset = SyntheticDataset(
        users=pd.DataFrame(users_rows),
        accounts=pd.DataFrame(accounts_rows),
        devices=pd.DataFrame(devices_rows),
        ips=pd.DataFrame(list(ips_map.values())),
        logins=pd.DataFrame(logins_rows).sort_values("timestamp").reset_index(drop=True),
        account_changes=pd.DataFrame(changes_rows).sort_values("timestamp").reset_index(drop=True),
        beneficiaries=pd.DataFrame(ben_rows).sort_values("added_at").reset_index(drop=True),
        transactions=pd.DataFrame(tx_rows).sort_values("timestamp").reset_index(drop=True),
        case_seeds=pd.DataFrame(case_seed_rows).sort_values("opened_at", ascending=False).reset_index(drop=True),
    )

    if save_dir is not None:
        dataset.save_csvs(save_dir)

    return dataset
