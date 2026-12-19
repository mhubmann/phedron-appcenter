# Phedron Order Manager — User Manual

Welcome to **Phedron Order Manager**. This quick guide explains how to sign in, personalize your workspace, configure and launch order simulations, and inspect live or historical results.

---

## 1. Signing In & User Menu Preferences

Sign in with your organization account when prompted. Access requires an operator permission profile; if you see an access notice, contact your workspace administrator.

Open the **User Menu** in the top navigation bar at any time to adjust your personal workspace settings:

- **Language:** Switch between English (`en-US`), Spanish (`es-ES`), Austrian German (`de-AT`), Japanese (`ja-JP`), and Hebrew (`he-IL`, with full right-to-left layout). Numbers, prices, and timestamps automatically format to your chosen language.
- **Theme:** Choose **Light**, **Dark**, or **System** to match your operating system appearance.
- **Text Scale:** Adjust interface text size smoothly between **85%** and **130%**, or reset back to **100%**.
- **Log Off & Idle Timeout:** Click **Log Off** to end your session safely. Inactive sessions automatically sign out after the configured idle period to protect your account.

---

## 2. Navigating the Workspace

Use the top navigation bar (or the **App Hub** cards) to switch between views:

- **App Hub:** Landing overview showing available modules and quick counts of configured Region Profiles, Business Profiles, Catalog Articles, and Recorded Simulation Runs. Click **Open Order Manager** to start a new run.
- **Order Manager:** Configure simulation settings, launch virtual shoppers, and monitor live progress.
- **Catalog & Customers:** Browse active products, generated or saved regional customers, and profile details.
- **Run History:** Review past and active simulations and reopen any run's transaction log.
- **Manual:** Open this User Manual directly inside the application whenever you need quick help.

---

## 3. Running a Simulation in Order Manager

Before clicking **Start Simulation**, configure the run on the left-hand control panel:

| Setting | Description |
| :--- | :--- |
| **Country & Region Profile** | Filter by country or select a region (such as Vienna, Madrid, London, or Ciudad de México). Click **Browse cities** under the selector to search covered cities and postal codes. |
| **ISIC Division & Business Profile** | Filter by Retail or Wholesale division and pick a business profile (such as Food, Fashion, Pharma, or Cash'n'Carry) to determine eligible product categories, basket sizes, and temperature mix. |
| **Number of Orders** | Total number of customer orders to simulate (within the selected region's configured cap, if set). |
| **Concurrent Shoppers** | Adjust the slider to control how many virtual shoppers shop in parallel (bounded by the region's minimum and maximum limits). |
| **Existing Customer Usage Rate** | Percentage of orders placed by existing regional customers instead of newly created customers (`0%` = all new, `100%` = reuse existing customers whenever available). If fewer matching customers exist in the database (including `0` on a fresh database), the simulation uses all available ones once and automatically generates the rest without interruption. |
| **Delivery Mode** | **Fast** runs immediately with no pauses, **Normal** simulates typical human pacing (`2–12s`), and **Slow** spreads calls out (`12–30s`) for steady background testing. |

Expand **Extended Options** under the Business Profile selector for temporary, single-run overrides: toggle individual **Article Categories** or **Temperature Contribution** zones using the eye icon, adjust **Average Order Lines** (`>= 1`) or **Outlier Exceed (%)**, and adjust enabled temperature weights (total enabled weight up to `100%`). Modified values are not saved and automatically revert to configuration defaults once order creation starts.

Click **Start Simulation** to launch the run, or click **Stop** at any time to halt remaining virtual shoppers cleanly.

---

## 4. Monitoring Live Progress & Shopper Activity

While a simulation runs, the right-hand dashboard updates automatically every few seconds:

- **Progress Bar:** Tracks completed outcomes (`Confirmed + Aborted + Failed`) against **Number of Orders**.
- **Outcome Counters:** Displays **Orders Confirmed**, **Aborted**, and **Failed** totals in real time.
- **Customer & Timeslot Counters:** Shows **New Customers** vs. **Reused Customers**, plus **Timeslot Adjustments** whenever a shopper negotiates a busy delivery slot.
- **Shopper Transaction Log:** Shows a chronological feed of shopper milestones:
  - Locking an available delivery slot (`RESERVATION_ACQUIRED`)
  - Switching to an alternative slot (`TIMESLOT_SWITCHED`) or reverting the last added item (`TIMESLOT_UNDO_LINE`) when a timeslot fills up
  - Canceling a reservation (`RESERVATION_ABORT`) or recovering after a transient error
  - Completing checkout (`ORDER_CONFIRMED`)

---

## 5. Inspecting Catalog, Customers & Run History

- **Articles Tab:** Search products by name, article number, or category, and filter by **Temperature Zone** (`Ambient`, `Chilled`, `Frozen`, `Controlled Room`, `Deep Frozen`).
- **Customers Tab:** Inspect stored customers, customer types/classifications, contact details, and regional delivery addresses.
- **Profiles Tab:** Filter and compare all Region Profiles (cities, postal coverage, shopper bounds) and Business Profiles (trade classification, average lines, outlier limit, and temperature mix).
- **Run History:** Click **Inspect Log** on any previous run row to reload its counters and full transaction log inside **Order Manager**.
- **Smart Search Tip:** Search fields across Catalog, Profiles, and this Manual are accent- and character-tolerant—for example, typing `i`, `u`, or `ss` matches `Í`, `ï`, `ü`, or `ß`.
