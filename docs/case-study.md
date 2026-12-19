# NEO Flyby Tracker, a case study

**Live app:** [neo-flyby-tracker.streamlit.app](https://neo-flyby-tracker.streamlit.app)

## The goal

I wanted a simple page that answers what most people ask when an asteroid is in the news. How close is it, how big is it, when does it pass, and should I worry. I also wanted each pass drawn to scale, because "0.3 lunar distances" means little until you see it.

## The first plan didn't hold up

The project started on NASA's NeoWs feed, the API most tutorials use. Before shipping, I checked it against JPL's close approach database for all of 2026. That changed the design.

JPL listed 173 passes closer than the Moon in 2026. NeoWs had 1 of them. Most close passes are small asteroids found a day or two before or after they pass, and NeoWs adds them later. NeoWs also had passes timed off by up to 3 days from JPL's current orbit, and it listed 47 passes twice under old and new names.

So JPL became the main source, and NeoWs became a cross-check. The app runs that check once a day and shows where the two disagree.

## What I built

- A list of every pass within 0.2 AU, soonest first, with size, speed and JPL's uncertainty.
- A lookup for any asteroid or comet, with its orbit, impact risk and every close approach from 1900 to 2200.
- A flyby chart for any pass, drawn to scale from JPL Horizons positions, and an animation that plays it out with the Moon where it really was.
- "Can I see it?", which gives predicted brightness, the equipment needed and where to look from your location.
- A "Found late" view, a famous passes list, a 3D orbit view, share images and a calendar feed.

## Decisions worth explaining

**Fail loudly.** If JPL's list can't load, the app stops with an error. It doesn't fall back to NeoWs, because that would quietly hide most of the closest passes.

**Say what's uncertain.** Sizes are shown as a range, since they're estimated from brightness. Of the 37 asteroids with a measured size that passed in 2026, 20 fell outside the estimated range. Times carry JPL's 3-sigma uncertainty, which for new finds can be more than a day.

**Keep the safety message plain.** The home page says in one sentence that no known asteroid has a meaningful chance of hitting Earth in the next 100 years, using the live count from JPL's impact watch list.

**Protect the key.** NASA's API key is used once a day for every visitor combined, stays in server secrets, and is scrubbed from error messages.

## Testing and checks

- 132 unit tests that run on every push, using saved answers so they don't depend on the network.
- A daily check against the live services, with known facts such as Apophis's 2029 distance.
- A check every six hours that opens the live app in a browser and waits for the home page. It also keeps the free host from putting the app to sleep.

## Load test

I opened many browser tabs at once against a local copy, with the browsers and server sharing 4 CPU cores. The first version spent about 0.7 seconds of server time per visit, mostly building the flyby animation. Caching that figure once per pass cut it to about 0.15 seconds.

| Tabs at once | Median load, before | Median load, after |
|---|---|---|
| 10 | 8.0 s | 5.1 s |
| 25 | 21.2 s | 14.4 s |
| 50 | 51.8 s | 28.3 s |

Nothing failed at any level, and peak server memory dropped from 774 MB to 382 MB.

## What I'd do differently

*Draft for robg587 to rewrite in their own words.*

- Check the data source against a second source on day one, not after building on it.
- Write the load test earlier. The animation cost was easy to fix once it was measured.
- Pick the final name before the first deploy. Renaming meant redeploying the app and updating every link.
