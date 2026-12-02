<p align="center">
  <img src="web/public/chrisdispatch-icon.png" width="88" height="88" alt="ChrisDispatch icon">
</p>

# ChrisDispatch

**Plan delivery routes, adjust loads across vehicles, and hand off a confirmed plan before trucks leave the warehouse.** ChrisDispatch is a dispatch workspace for food wholesalers, store replenishment teams, and local delivery fleets running multiple vehicles and stops each day.

Dispatchers can turn order and driver spreadsheets into a route plan they can review on a map and timeline. When a customer changes their receiving hours or a vehicle is close to capacity, the team can adjust the affected routes and share the updated plan with the warehouse and drivers.

![ChrisDispatch Plan interface with a Montreal delivery map and five driver timelines](docs/quickstart-images/montreal-plan.png)

*Current Plan interface with 38 sample stops and five demo drivers.*

## What dispatch teams can do

- **Create a delivery project.** Organize each delivery day by city and date, and keep separate plans for different runs.
- **Import orders and drivers.** Bring in orders, delivery addresses, quantities, receiving windows, driver shifts, and vehicle capacity. Review import issues before saving.
- **Plan and assign stops.** Group nearby deliveries on the map, assign them to drivers by area, and track orders that still need a vehicle.
- **Rebalance loads and add late orders.** Move a stop or a group of stops to a nearby route when a vehicle is close to capacity. Review the affected routes before departure.
- **Reschedule deliveries.** Reorder stops when a store changes its receiving window. Check estimated arrivals and late-stop alerts on the driver timeline.
- **Dispatch and hand off the plan.** Review the routes in the dispatch view, mark routes as dispatched, and export route details, driver summaries, and the loading sequence for the warehouse.

## Dispatch planning in practice

A wholesale team has one truck serving several downtown stores and another covering the neighboring area. The downtown truck is approaching capacity, and a customer has added an order after planning started. The dispatcher can find the added stop on the map, compare the two routes, and move a nearby group to the truck with room. The timeline shows how the change affects arrival estimates. Once the routes are confirmed, the warehouse can work from the updated loading sequence.

## Dispatch assistant pilot

The assistant is being tested on historical plans. It proposes vehicle assignments and stop sequences for comparison with the dispatcher's decisions. Recurring disagreements can surface questions about territory boundaries, load balancing, and one-off exceptions.

## Documentation

[Quick start](docs/快速上手.md) · [Agent workflow](AGENTS.md) · [Development and deployment](DEVELOPMENT.md)
