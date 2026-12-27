# Kargozen

*Cargo* + *zen*: an ERPNext app for logistics teams. It suggests the best truck for a load, calculates fuel and CO2e, and tracks the order through to the Sales Invoice.


## Install

```bash
# from the bench folder
bench get-app https://github.com/resilient-tech/india-compliance --branch version-16
bench get-app /path/to/kargozen      
bench --site your.site install-app india_compliance
bench --site your.site install-app kargozen
bench build
bench restart                        
```

India Compliance is optional: everything except the e-way bill works without it.

If you installed an earlier version of this app, remove it first with `bench --site your.site uninstall-app` and that name. **This deletes the records you entered in it**, so export anything you want to keep.

Give users the **Cargo User** or **Cargo Manager** role. They also need normal ERPNext read access to Customer, Company, Driver and Item, for example through Sales User. Delivery Notes need Stock User, and invoices need Accounts User.

To try it quickly, finish the ERPNext setup wizard, then open **Kargozen Settings** and press **Load Demo Data**. Demo prices and truck specifications are examples.

## From Sales Order to e-way bill

1. On **Item**, open **Cargo Package**: stock units per package, package size, load type. Enter the item's weight just above.
2. On the submitted **Sales Order**: Create > Cargo Order. Packages, weight, places and customer are filled in and a truck is suggested. For part shipments, lower the quantity; the rest stays open for the next cargo order.
3. Submit the **Cargo Order**, then Create > Delivery Note. It holds exactly the goods on that cargo order, with vehicle number, driver, transporter, transport mode, distance and LR number filled in.
4. Submit the Delivery Note, then press **E-way Bill** on the Cargo Order. It lists anything missing, or lets you choose the document:
   - **Sales Invoice** for an ordinary sale. The e-way bill is a Tax Invoice with supply type Supply.
   - **Delivery Note** for job work, own use or other movement without an invoice. The e-way bill is a Delivery Challan.
5. On that document: e-Waybill > Generate. With the GST API set up in India Compliance it is issued directly; otherwise you download a JSON file and upload it to the e-way bill portal.

You can also start from an existing Delivery Note with Create > Cargo Order.

The e-way bill number comes back to the Cargo Order and waybill. If a trip starts without one, the app warns, stops or stays silent, as chosen in Kargozen Settings. That check compares the value with the GST Settings threshold only. State rules and exempt goods are for you to judge.

Turn on **Enable e-Waybill** in GST Settings, and **e-Waybill from Delivery Note** if you use the challan route. A truck's Registration No must be its real number plate, because it is printed on the e-way bill.

## Set up your own data

1. **Fuel Type**: enter your price per unit. Emission factors are filled in; check that they suit your country.
2. **Truck Type**: payload, inside measurements, empty and full-load consumption per 100 km, running cost.
3. **Cargo Truck**: one record per vehicle, with document expiry dates and hazardous approval.
4. **Cargo Route**: distance, terrain and road type for trips you repeat.
5. **Transport Mode**: cost per tonne-km for rail, sea and air, if you use them. Sea is offered only on routes that list it under Also Possible By.
6. **Settings**: Freight Item, target margin, driving hours per day.

## How a truck is chosen

**Step 1, hard rules.** A truck is ruled out, with the reason shown, if:

- its body does not suit the load type, or it lacks temperature control or hazardous approval
- a package is too large or too heavy, or the load needs too many round trips
- the trip is longer than the truck type's limit (useful for electric and small trucks)
- the route is long and it would need repeat trips while another truck can take everything at once
- it is under maintenance, inactive, or booked on an overlapping trip
- its insurance, fitness certificate or permit expires before the trip ends

Fit is checked by placing the packages in the load space in 3D, respecting Stackable and Can Be Turned. If measurements are missing, only weight and volume are compared, and the suggestion says so.

**Step 2, scoring.** The remaining trucks get 0 to 100 on cost, carbon, time, use of space and on-time record. The order's priority (Balanced, Lowest Cost, Lowest Carbon, Fastest) sets the weights. Trucks that miss the deliver-before time rank last.

**Step 3, learning.** At delivery the dispatcher enters actual fuel. The app compares it with the estimate and corrects later estimates for that truck and truck type. The correction is gradual, and implausible figures are ignored.

If none of your trucks fits, the app suggests truck types to hire.

**AI advisor (optional).** Connect any OpenAI-compatible language model in Settings to get a short written recommendation on the order. It reads the calculated options and cannot change them. Load, place names, route and truck figures are sent to that service; customer names are not.

## Formulas

| Figure | Calculation |
| --- | --- |
| Consumption per 100 km | empty + (full - empty) x load / payload |
| Fuel | (loaded km + empty km) x consumption x terrain and road surcharge, plus cooling fuel, x learned correction |
| Fuel to fill | fuel x (1 + reserve) |
| CO2e, well to wheel | fuel x (exhaust factor + upstream factor) |
| Intensity | CO2e / (tonnes x one-way km) |
| Cost | fuel x price + km x cost per km + fixed cost x loads |
| Other modes | tonnes x km x factor per tonne-km |

Default emission factors: UK Government GHG Conversion Factors 2026 for fuels and freight modes; CEA CO2 Baseline Database v22.0 (India, FY 2025-26) for grid electricity. The CEA figure is CO2 only. All are editable. Terrain and road surcharges, speeds, and rail, sea and air distances and waiting times are planning assumptions: adjust them to your operation.

## Tracking and billing

Submit an order to book the truck, then use the **Tracking** menu: Start Trip, Update Location, Put on Hold, Mark Delivered. Customers follow it at `/cargo-tracking` with the tracking number; that page shows your company name but no prices, customer, driver or staff names. Order numbers such as CARGO-2026-00001 work there only for signed-in staff, because they are easy to guess. The page updates by itself every minute, and the position on the road comes from GPS when it is on, and is estimated from the schedule otherwise. **Create > Sales Invoice** bills freight and services. The **Cargo Waybill** print format is included.

## Live GPS

When GPS is on, the Cargo Order, the truck and the public tracking page update by themselves. Positions are saved only from Start Trip until delivery, and deleted after 90 days (change this in Log Settings).

**On the truck (recommended).** Open the Cargo Truck and press **Set Up GPS**. Install the free Traccar Client app on the phone in the truck and scan the code. It reports in the background with the screen off, stores positions while there is no signal, and works without HTTPS. GPS devices that support the OsmAnd protocol can use the same address and device ID.

**Driver link.** On a booked Cargo Order: Tracking > Driver GPS Link. Good for hired vehicles, because it belongs to one trip.

- On an **http** site, the link guides the driver to the same free app: install, set up with one tap, start. Browsers never give a position to an http page, whatever the site does.
- On an **https** site, the driver can also share straight from the browser. That page must stay open with the screen on.

The link shows the driver whether positions arrive. Nothing is saved until the office presses Tracking > Start Trip.

Customers see the nearest town. To let them open the exact position on a map, turn on the option in Kargozen Settings. Tell drivers that their trip is tracked.

Towns are found offline from a GeoNames list (geonames.org, CC BY) covering India, Nepal, Bangladesh, Bhutan and Sri Lanka. No position is sent to a map service.

## Limits

- Distance is entered by you or taken from a Cargo Route. There is no map service. GPS does not change the expected delivery time.
- One order uses one truck (with repeat trips if needed). Orders are not combined into shared loads.
- Axle load limits and legal weight limits are not checked.
- Rail, sea and air figures exclude the road leg to and from the terminal.

## Tests

```bash
bench --site test.site set-config allow_tests true
bench --site test.site run-tests --app kargozen
```
