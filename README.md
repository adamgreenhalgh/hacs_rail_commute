# Rail Commute UK

A Home Assistant integration that shows the trains worth catching on your commute, given the ticket you hold. The examples use Didcot Parkway to Farringdon, changing at Reading and Paddington, with splits at Twyford or Maidenhead.

- **Ticket switch.** With a split ticket, only trains that call at the split station count. If a train drops that stop on the day, it drops off the list too. "Any train" is for season and off-peak tickets.
- **Time limits.** Pick the off-peak code printed on your ticket (C4, FO or O9), and whether you used a Network Railcard. Trains you can't use drop off the list, with the reason shown.
- **Changes at Reading.** Direct trains and connections are compared together. A direct train wins unless changing saves at least 5 minutes.
- **Live connections.** If a delay breaks your connection, the journey is planned again on the next one.
- **Both directions**, plus the Elizabeth line status from TfL.

## Install

1. Push this folder to a GitHub repository. The manifest assumes `adamgreenhalgh/hacs_rail_commute`; change the links in `manifest.json` if you use another name.
2. In HACS, open the menu, choose **Custom repositories**, add the URL as an **Integration**, then download it.
3. Restart Home Assistant.

Or copy `custom_components/rail_commute_uk` into your `config/custom_components` folder and restart.

## Set up

1. Register at [raildata.org.uk](https://raildata.org.uk) and subscribe to **Live Departure Board**, version 1.1 (free).
2. Open the subscription's **Specification** tab and copy the consumer key.
3. In Home Assistant, go to **Settings > Devices & services > Add integration > Rail Commute UK**.
4. Enter three-letter station codes, for example `DID`, `RDG`, `PAD` and splits `TWY, MAI`.
5. Open the integration's options and set your own timings:

| Option | Default |
| --- | --- |
| Home to the platform | 10 min |
| Shortest change between trains | 5 min |
| Between Paddington and Farringdon, including the walk and wait | 20 min |

## Entities

| Entity | Meaning |
| --- | --- |
| `select.rail_commute_ticket` | Split at Twyford, Split at Maidenhead, or Any train |
| `select.rail_commute_time_limits` | No time limits, Off-peak C4, FO or O9 |
| `switch.rail_commute_network_railcard` | Applies the railcard's 10:00 weekday start |
| `sensor.rail_commute_ticket_rules` | The ticket in use. `rules` sets out what it allows, `sources` links to the official pages |
| `sensor.rail_commute_elizabeth_line` | Line status |
| `sensor.to_work_next_train` | Expected departure. `journeys` lists the next six; `skipped` says what was left out and why |
| `sensor.to_work_leave_by` | When to leave for the next train you can still reach |
| `sensor.to_work_arrival` | Expected arrival at Farringdon |
| `sensor.to_work_platform`, `_route`, `_delay` | Details of the next train |
| `binary_sensor.to_work_disruption` | On for a cancellation, a delay of 5 minutes or more, a broken connection or Elizabeth line trouble. See `reasons` |

The same set exists for `to_home`. There, "leave by" is when to leave Farringdon and "arrival" is at Didcot Parkway station.

## Dashboard

Paste this into a dashboard as a **Manual** card.

```yaml
type: vertical-stack
cards:
  - type: entities
    title: Your ticket
    entities:
      - entity: select.rail_commute_ticket
      - entity: select.rail_commute_time_limits
      - entity: switch.rail_commute_network_railcard
  - type: markdown
    content: |
      {% set rules = 'sensor.rail_commute_ticket_rules' %}
      **{{ states(rules) }}**
      {% for rule in state_attr(rules, 'rules') or [] %}
      - {{ rule }}
      {%- endfor %}
      {% if state_attr(rules, 'sources') %}
      {% if not state_attr(rules, 'off_peak_limits_today') and not state_attr(rules, 'railcard_limits_today') %}
      ✅ No time limits today
      {% endif %}
      {% for link in state_attr(rules, 'sources') %}[Official rules {{ loop.index }}]({{ link }}) {% endfor %}· checked {{ state_attr(rules, 'rules_checked') }}
      {% endif %}
  - type: markdown
    title: To work
    content: |
      {% set trains = state_attr('sensor.to_work_next_train', 'journeys') or [] %}
      {% set skipped = state_attr('sensor.to_work_next_train', 'skipped') or [] %}
      Elizabeth line: {{ states('sensor.rail_commute_elizabeth_line') }}
      {% if is_state('binary_sensor.to_work_disruption', 'on') %}
      ⚠️ {{ state_attr('binary_sensor.to_work_disruption', 'reasons') | join('; ') }}
      {% endif %}
      {% if trains %}
      | Train | Expected | Plat | Route | Farringdon |
      | --- | --- | --- | --- | --- |
      {% for t in trains -%}
      | {{ t.scheduled }} | {{ t.expected }} | {{ t.platform or '-' }} | {{ t.route }} | {{ t.arrival }} |
      {% endfor %}
      {% else %}
      No trains you can use in the next two hours.
      {% endif %}
      {% if skipped %}
      **Not on this ticket, or not worth taking**
      {% for t in skipped %}
      - {{ t.scheduled }}: {{ t.reason }}
      {%- endfor %}
      {% endif %}
```

For the way home, copy the last card and change `to_work` to `to_home`.

## Time limits

| Code | Going in | Coming home |
| --- | --- | --- |
| C4 | Must reach London at 10:00 or later | Not before 10:00, or on GWR trains leaving Paddington from 16:01 to 19:00 |
| FO | From Twyford 09:11, Maidenhead 08:44, Reading 09:15 (others are in `restrictions.py`), and must reach London at 10:00 or later | Not before 09:30, or on 35 named GWR trains from 16:00 to 19:00 |
| O9 | From Twyford 09:11, Maidenhead 09:19, Reading 09:31, elsewhere 09:30 | Not before 09:30, or on 37 named GWR trains from 16:00 to 19:06 |

They apply from Monday to Friday, except bank holidays. With a split ticket, the code is taken to be the one on the London half. Each code is a copy of National Rail's page on the date shown as `rules_checked`, so check [your code](https://www.nationalrail.co.uk/ticket-types/validity/c4/) if a fare depends on it. To update one, edit `restrictions.py`.

## Automation

Change the notify action to your own phone.

```yaml
alias: Commute disruption
triggers:
  - trigger: state
    entity_id: binary_sensor.to_work_disruption
    to: "on"
conditions:
  - condition: time
    after: "06:30:00"
    before: "09:30:00"
    weekday: [mon, tue, wed, thu, fri]
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: Trains to work
      message: "{{ state_attr('binary_sensor.to_work_disruption', 'reasons') | join('; ') }}"
```

## Limits

- It does not know fares, Advance tickets tied to one train, operator-only tickets, or time limits on the home half of a split.
- A Network Railcard is valid a little before 10:00 from some stations. Those exceptions are not included.
- One-off bank holidays, and Christmas easements after January 2027, are not included.
- Split stations must be between the change and London.
- Paddington to Farringdon is a fixed allowance, not a live plan. A Reading train that runs through on the Elizabeth line is still timed as if you changed at Paddington.
- The feed looks about two hours ahead and is checked every two minutes.

## Tests

```sh
pip install -r requirements_test.txt
python -m pytest
```

Train data: National Rail Enquiries, via the Rail Data Marketplace. Line status: TfL.
