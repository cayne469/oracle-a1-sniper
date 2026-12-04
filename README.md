# Oracle A1.Flex Sniper — free GitHub Actions

Retries creating an Oracle Cloud **Always Free** `VM.Standard.A1.Flex`
instance (`polymarket-bot-paper-a1`, Canonical Ubuntu 24.04, us-ashburn-1)
every 5 minutes until a slot opens. Costs $0: public repo, GitHub Actions
free minutes, Always Free VM. Never upgrades the account, never spends
money, never touches the existing micro VM.

## How it works

- `oracle_sniper.py` — checks if the VM already exists; if not, tries
  AD-1 → AD-2 → AD-3, shapes 2/12 → 1/6 → 1/12 → 2/6, retrying every
  60 seconds for ~4.5 minutes per run. On success it waits for RUNNING
  and prints the public IP.
- `.github/workflows/oracle-a1-sniper.yml` — schedule `*/5 * * * *`
  (GitHub's fastest schedule) plus manual `workflow_dispatch`.

## Secrets (repo → Settings → Secrets and variables → Actions)

| Name | Value |
|---|---|
| `OCI_USER` | OCI user OCID |
| `OCI_TENANCY` | OCI tenancy OCID (also the root compartment) |
| `OCI_FINGERPRINT` | API key fingerprint |
| `OCI_REGION` | `us-ashburn-1` |
| `OCI_PRIVATE_KEY` | Full contents of the API private key `.pem` file |

## After it grabs the VM

1. Check the run log for the public IP.
2. Migrate the bot to the new VM (copy the bot dir, install deps, start
   services, verify the record carried over, then stop the old micro VM —
   do **not** delete the old instance until told to).
3. Disable this workflow (Actions tab → select workflow → Disable) so it
   stops checking.
