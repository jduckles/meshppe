# AREC MeshCore Personnel Safety Project

## Project Plan

**License:** CC0 1.0 Universal — No rights reserved. This document is released into the public domain.

---

## Overview

This project pilots MeshCore mesh networking technology as a personnel safety and coordination capability for Amateur Radio Emergency Communications (AREC) operations. It sits within a broader context of existing personnel tracking practice in New Zealand Search and Rescue — most notably the use of APRS (Automatic Packet Reporting System) position beaconing via Tait radios in LandSAR operations, feeding location data into tools such as SARTrack.

AREC's core value proposition in emergency response is extending communications capability into areas where cellular infrastructure is absent or overwhelmed. This project applies that same principle to personnel safety — exploring how a layered, multi-protocol approach to location awareness can provide robust force protection and coordination across the full range of environments AREC operates in, from urban exercises to remote backcountry SAR deployments.

The project is designed as a modular, interoperability-first architecture — treating communications, operations, and system integration as separate but well-tested concerns. All designs, findings, and documentation will be shared openly for use by other organisations worldwide.

---

## Context: The Current State of Personnel Tracking in LandSAR

LandSAR operations in New Zealand currently use APRS position beaconing as a primary method of tracking field personnel. Tait radios equipped with APRS capability periodically transmit GPS position data as radio packets. These packets are received by fixed or portable repeaters, and surfaced in operational tools — primarily SARTrack — giving incident management teams a common operating picture of where their people are.

This is a proven, effective approach. However it has limitations:

| Limitation | Detail |
|---|---|
| **Infrastructure dependency** | APRS iGates require internet connectivity to feed SARTrack; in remote areas this path can be broken |
| **Coverage gaps** | VHF APRS coverage is terrain-dependent; deep valleys and remote areas may struggle |
| **Single protocol** | Reliance on a single beaconing method creates a single point of failure for location awareness |
| **One-way data** | Traditional APRS beaconing is largely one-way; it shows where people are but offers limited two-way coordination capability |
| **Device cost and bulk** | Full Tait radio setups are relatively expensive and operationally significant pieces of kit |

This project does not seek to replace APRS or Tait radio infrastructure. It seeks to complement and extend it — adding resilience, coverage, and capability through additional protocols and lightweight devices.

---

## A Multi-Protocol Approach to Personnel Location

The core architectural principle of this project is that no single technology should be the sole source of truth for personnel location. Different technologies have different strengths, coverage characteristics, and failure modes. A layered approach — where multiple protocols contribute location data to a common operational picture — is more resilient than any single solution.

### Protocol Layers Under Consideration

| Layer | Technology | Strengths | Limitations |
|---|---|---|---|
| **Primary (existing)** | APRS via Tait radios | Proven, integrated with SARTrack, familiar to operators | Coverage gaps, infrastructure dependency, cost |
| **Mesh layer (this project)** | MeshCore / LoRa mesh | Infrastructure-independent, self-healing, low cost, two-way messaging | Shorter range per hop, newer technology |
| **Supplementary monitoring** | Low-cost SDR receivers monitoring APRS RF | Can receive APRS packets locally without internet; bridge to other systems via Starlink or mesh | Receive-only without additional hardware |
| **Cellular / app layer** | LandSAR apps, D4H mobile, custom AREC apps | Rich UI, familiar to users, integrates with existing workflows | Requires mobile signal — fails in remote areas |
| **Satellite layer** | Starlink (portable) | Restores internet backhaul in remote areas; enables cloud tool access | Cost, setup time, power requirements |

The goal is not to run all of these simultaneously in every deployment — it is to understand which combinations work in which environments, and to build the integration pathways so that data from any layer can flow into any operational display tool.

### Illustrative Deployment Scenarios

**Urban or peri-urban operation (cell coverage present)**
- D4H and LandSAR apps / messaging systems provide location via cellular / mobile data
- APRS via Tait radios provides radio-based backup
- MeshCore tags provide an additional independent layer and two-way messaging
- All feeds potentially visible in SARTrack or D4H (future)

**Remote backcountry SAR (no cell coverage)**
- APRS via Tait radios is primary, but coverage may be partial
- MeshCore mesh deployed via portable repeaters at forward base and along approach routes
- SDR receiver at forward base captures local APRS packets; Starlink backhaul relays data to SARTrack
- MeshCore provides location and messaging where APRS coverage fails
- D4H and app-based tools accessible via Starlink at forward base

**Degraded infrastructure (disaster scenario)**
- Cellular and internet infrastructure unavailable
- MeshCore mesh operates fully independently
- APRS operates independently on RF
- Local SARTrack instance or equivalent can operate without internet if needed
- Starlink provides restoration of cloud tool access when deployed

---

## Integration with D4H

D4H is used by many New Zealand emergency response organisations for personnel management, incident logging, and operational coordination. It includes capability for tracking personnel availability, qualifications, and deployment status.

D4H does not natively provide real-time field location tracking in the way SARTrack does — it is primarily an incident and personnel management platform rather than a live mapping tool. However there are meaningful integration opportunities:

| Opportunity | Description |
|---|---|
| **Personnel deployment status** | MeshCore check-in/check-out events could update D4H personnel status automatically |
| **Incident linkage** | Location data from mesh or APRS could be associated with D4H incident records |
| **API integration** | D4H provides API access; a middleware layer could push location events from mesh or APRS into D4H records |
| **Offline resilience** | D4H requires internet; Starlink backhaul restores D4H access in remote areas, making it viable beyond cell coverage |
| **Unified personnel picture** | Combining D4H personnel data (who is deployed, what qualifications they hold) with live location data creates a richer force protection picture than either system alone |

This project will explore the possibilities of future integration pathways practically, identifying what is achievable with low-cost, open tooling and what would require more significant development investment.

---

## Custom Application Opportunities

Beyond existing tools, there is an opportunity to consider what a purpose-built AREC or LandSAR application layer could look like — one designed from the ground up to aggregate location data from multiple protocols and present it in a unified operational display.

This is not a deliverable of this project, but the architecture being tested here is designed to make such an application straightforward to build. By treating the mesh, APRS, and other location sources as data feeds into a common integration layer, the display and interaction logic becomes separable from the underlying communications infrastructure.

Considerations for any future application layer:

- **Protocol agnostic ingestion** — accept location data from MeshCore, APRS, cellular apps, and other sources
- **Offline-first design** — function without internet; sync when connectivity is available via Starlink or cellular
- **Open standards** — use open data formats to avoid lock-in and enable interoperability with SARTrack, D4H, and other tools
- **Role-appropriate views** — field personnel, team leaders, and incident management may need different views of the same data
- **Audit trail** — location history and communications logs for post-incident review and reporting

---

## Goals

- Evaluate MeshCore as a PPE solution for AREC personnel safety and coordination
- Produce a written report with findings, recommendations, SOPs, and case studies (due before December 2026)
- Explore and document integration pathways between mesh technology, APRS infrastructure, and existing IMS and personnel management tools
- Establish a modular, layered location and communications architecture that can feed personnel and operational data into multiple information systems
- Demonstrate how AREC's radio expertise can extend the reach of digital personnel tracking tools beyond cellular coverage areas
- Share all designs, findings, and documentation openly for use by other organisations

---

## Outcomes

| Outcome | Description | Target |
|---|---|---|
| Written Report | Effectiveness of MeshCore as PPE; recommendations on issuance to members; SOPs and case studies | Before December 2026 |
| SOP Documentation | Guidance for operational use of MeshCore tags across deployment scenarios | Ongoing, finalised with report |
| Integration Review | Documented integration opportunities across MeshCore, APRS, SARTrack, D4H, and app layers | Ongoing |
| Open Hardware Designs | Repeater build documentation, BOM, and design considerations published openly | During project |
| Architecture Reference | A documented multi-protocol location architecture reusable by other organisations | With final report |
| Training Event | Regional training across Southland and Otago | TBD — separate grant |

---

## Scope

### In Scope

- MeshCore tags deployed as PPE for AREC personnel during training and operational activities
- Ad hoc and infrastructure-connected mesh deployment in field environments
- Personnel geolocation and short message passing during SAR support activities
- Exploration of integration with SARTrack, D4H, and APRS infrastructure
- Low-cost SDR monitoring of APRS RF as a supplementary location input
- Starlink as a backhaul option for bringing data to other views (ie SARTrack) 
- Documentation and open sharing of all designs, protocols, and findings

### Out of Scope

- Full production deployment (this is a pilot and proof of concept)
- Replacement of existing APRS, Tait radio, or SARTrack infrastructure
- Development of a custom application (identified as a future opportunity)
- Direct management of SAR field teams (focus is AREC personnel safety within SAR contexts)

---

## Approach

### Layered Architecture

```
┌─────────────────────────────────────────────────────┐
│              Operational Display Layer               │
│         SARTrack · D4H · Future App Layer            │
└────────────────────┬────────────────────────────────┘
                     │
┌────────────────────▼────────────────────────────────┐
│              Integration / Backplane Layer           │
│     API bridges · SDR APRS capture · Starlink        │
│         backhaul · open data formats                 │
└──────┬──────────────┬───────────────┬───────────────┘
       │              │               │
┌──────▼──────┐ ┌─────▼──────┐ ┌─────▼──────────────┐
│  MeshCore   │ │    APRS    │ │  Cellular / App     │
│  LoRa Mesh  │ │ Tait Radio │ │  D4H Mobile         │
│  (this      │ │ (existing) │ │  LandSAR App        │
│  project)   │ │            │ │  (coverage dependent)│
└─────────────┘ └────────────┘ └────────────────────┘
```

Each layer is independently functional. The integration layer is the key contribution of this project — creating pathways for data to flow between layers and into operational display tools, without any single layer being a dependency for the others.

---

## Equipment

> *Costs below are indicative examples for reference by other organisations. No funding amounts are included in this plan.*

| Item | Purpose | Approx. Unit Cost (NZD) | Qty | Notes |
|---|---|---|---|---|
| WisMesh Tags | Personnel PPE tracking devices | ~$80 | 6 | Turnkey, ready to deploy |
| Repeater Kits | Deployable mesh infrastructure | ~$150 | 3 | Open hardware design; BOM to be published |
| SDR Receiver Module | Local APRS packet capture independent of internet | Low cost | 1 | Supplementary; explore as part of integration work |

**Repeater notes:** Three repeaters from the national Severe Weather project stock may be made available, subject to backfill arrangements. Deployable repeater designs will be documented and shared openly.

---

## Workplan

```
Phase 1 — Setup & Initial Deployment
├── Confirm equipment procurement and repeater arrangements
├── Configure tags and repeaters for operational use
├── Establish baseline test environment
├── Document existing APRS / SARTrack workflow as baseline comparison
└── Document initial setup and configuration

Phase 2 — Testing & Training
├── Deploy during AREC training exercises
├── Test ad hoc mesh at forward base locations
├── Test alongside existing APRS infrastructure
├── Begin drafting SOPs based on field experience
├── Explore SDR-based APRS capture and integration options
└── Identify integration opportunities with SARTrack and D4H

Phase 3 — Operational Trials
├── Deploy during live SAR support activities
├── Capture case studies (target: one to two)
├── Test layered location awareness in low/no coverage environments
├── Trial Starlink backhaul as connectivity restoration for cloud tools
├── Document integration pathways practically achieved
└── Refine SOPs based on operational experience

Phase 4 — Reporting & Sharing
├── Finalise written report (findings, recommendations, SOPs, case studies)
├── Publish open hardware designs and BOM for repeaters
├── Publish multi-protocol architecture reference documentation
├── Share report with TAC and national management group
├── Identify recommendations for national PPE issuance policy
└── Contribute findings to international AREC/ARES/SAR community

Phase 5 — Regional Training (Separate Grant — TBD)
├── Bring together mesh users across Southland and Otago
├── Field deployment exercises and protocol sharing
├── Include APRS and mesh interoperability in training content
└── Inform regional teams on leveraging community mesh during operations
```

---

## Reporting

All project outputs will be shared with:

- AREC Technical Advisory Committee (TAC)
- AREC National Management Group
- The broader AREC, LandSAR, and emergency communications community

All documentation, designs, and findings will be released under CC0 (public domain) for use by any organisation.

---

## Notes for Other Organisations

This project is designed to be replicable. The core insight — that APRS, mesh networking, cellular apps, and satellite backhaul can be treated as complementary layers rather than competing solutions — is applicable to any emergency communications organisation operating across varied terrain and infrastructure environments.

The equipment choices, open hardware designs, and documented SOPs are intended to allow other AREC regions, ARES groups, LandSAR teams, or equivalent organisations to adopt a similar approach with minimal cost and effort. The modular architecture means components can be adopted independently based on local needs and existing infrastructure.

Organisations already using SARTrack and Tait APRS infrastructure can adopt the mesh layer as an additive capability without replacing anything. Organisations using D4H can explore the integration pathways documented here to extend location awareness into their existing personnel management workflows.

The fundamental principle — using radio expertise to extend digital safety tools beyond the edge of cellular coverage — is directly transferable to any context where people operate in environments where mobile networks cannot be relied upon.

---

*This document is released under CC0 1.0 Universal. You may copy, modify, and distribute this work without permission.*

## Tracker demo

[`tracker/`](tracker) shows MeshCore tags with GPS on a map (NZ Topo50) and serves their positions as JSON,
GeoJSON, GPX, NMEA, CoT, APRS, Cayenne LPP and MQTT. Tags are added to named operations by public key.
