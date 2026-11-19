# DriftMind for Cumulocity: licences

This repository and its releases hold three kinds of material, each under its
own licence.

| Material | Files | Licence |
|---|---|---|
| The DriftMind packages | `driftmind.zip` (the application) and `driftmind-cumulocity-<version>.zip` (the microservice), attached to each release | The package licence below |
| The installer and the demo scripts | `deploy.py`, `test_deploy.py` and everything under `demo/` except `demo/data/` | MIT, see [LICENSE-MIT](LICENSE-MIT) |
| The simulated plant data | `demo/data/plant-telemetry.csv` and `demo/data/plant-episodes.json` | GNU General Public License v3, see [demo/data/README.md](demo/data/README.md) and [demo/data/COPYING](demo/data/COPYING) |

The open-source components inside the packages keep their own licences,
listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Package licence

Thingbook Technologies Ltd ("Thingbook") licenses the DriftMind packages
(together "the Packages") to you on the terms below. The Packages are
licensed, not sold. By installing or using them you accept these terms.

### 1. What you may do

Thingbook grants you a non-exclusive, non-transferable, royalty-free licence
to download, install and use the Packages in Cumulocity tenants that you
control, for use with a DriftMind account that you hold.

### 2. What you may not do

You may not redistribute, sell, rent, sublicense or host the Packages or any
part of them for third parties; decompile, disassemble or otherwise reverse
engineer them, except to the extent that applicable law expressly permits it
despite this restriction; or remove or alter the notices in them.

### 3. The DriftMind service

The Packages connect your tenant to the DriftMind service. Your use of the
service is governed by the DriftMind terms of service and by your account.
The Packages send your DriftMind API key to the DriftMind API at the address
you configure and, for the devices you choose to monitor, their
measurements. They store the key in your tenant, encrypted by Cumulocity.

### 4. Third-party components

The Packages contain open-source components, listed with their licences in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Those licences apply to
those components.

### 5. No warranty

The Packages are provided "as is", without warranty of any kind, express or
implied, including the warranties of merchantability, fitness for a
particular purpose and non-infringement. You install and run them at your
own risk.

### 6. Limitation of liability

To the extent permitted by law, Thingbook is not liable for any indirect,
incidental, special or consequential damages, or any loss of data, profit or
business, arising from the Packages or their use, and Thingbook's total
liability under this licence does not exceed the amount you paid for the
Packages, which is zero.

### 7. Term

This licence lasts until you stop using the Packages or breach it. On a
breach it ends automatically; you must then remove the Packages from your
tenants. Sections 4 to 8 survive.

### 8. Law

This licence is governed by the laws of [JURISDICTION OF THINGBOOK
TECHNOLOGIES LTD], and its courts have exclusive jurisdiction.

Contact: [legal contact of Thingbook Technologies Ltd].
