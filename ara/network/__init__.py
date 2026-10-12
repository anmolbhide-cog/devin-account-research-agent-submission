"""Rep relationship map: the rep's own exported LinkedIn connections as a source of warm paths.

Ported from GTM OS (lib/network.ts, network-enrich.ts, network-ask.ts). Modules:
  connections  CSV parsing, models, keys, persistence (context/reps/<rep_id>/network.json)
  layout       deterministic orb / cluster / spoke layout and the five views (port of layoutNetwork)
  enrich       Crustdata person enrich (1 credit per matched profile) and account-scoped 2nd degree
  ask          questions over the roster through the reasoning model
  paths        first_degree / connection_alumni / connection_bridge / second_degree WarmPaths
  routes       FastAPI router mounted by ara/api.py
  cli          `ara network ...` typer sub-app
"""
