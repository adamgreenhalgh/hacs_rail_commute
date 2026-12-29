# Rail Commute UK

A Home Assistant integration that shows the trains worth catching on your commute, given the ticket you hold. The examples use Didcot Parkway to Farringdon, changing at Reading and Paddington, with splits at Twyford or Maidenhead.

- **Ticket switch.** With a split ticket, only trains that call at the split station count. If a train drops that stop on the day, it drops off the list too. "Any train" is for season and off-peak tickets.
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
| `sensor.rail_commute_elizabeth_line` | Line status |
| `sensor.to_work_next_train` | Expected departure. `journeys` lists the next six; `skipped` says what was left out and why |
| `sensor.to_work_leave_by` | When to leave for the next train you can still reach |
| `sensor.to_work_arrival` | Expected arrival at Farringdon |
| `sensor.to_work_platform`, `_route`, `_delay` | Details of the next train |
| `binary_sensor.to_work_disruption` | On for a cancellation, a delay of 5 minutes or more, a broken connection or Elizabeth line trouble. See `reasons` |

The same set exists for `to_home`. There, "leave by" is when to leave Farringdon and "arrival" is at Didcot Parkway station.

## Dashboard card

```yaml
type: markdown
title: To work
content: |
  {% set trains = state_attr('sensor.to_work_next_train', 'journeys') or [] %}
  **{{ states('select.rail_commute_ticket') }}** · Elizabeth line: {{ states('sensor.rail_commute_elizabeth_line') }}
  {% if is_state('binary_sensor.to_work_disruption', 'on') %}
  ⚠️ {{ state_attr('binary_sensor.to_work_disruption', 'reasons') | join('; ') }}
  {% endif %}

  | Train | Expected | Plat | Route | Farringdon |
  | --- | --- | --- | --- | --- |
  {% for t in trains -%}
  | {{ t.scheduled }} | {{ t.expected }} | {{ t.platform or '-' }} | {{ t.route }} | {{ t.arrival }} |
  {% endfor %}
```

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

- It checks where trains call, not fares. It does not know about off-peak times, Advance tickets tied to one train, or operator restrictions.
- Split stations must be between the change and London.
- Paddington to Farringdon is a fixed allowance, not a live plan. A Reading train that runs through on the Elizabeth line is still timed as if you changed at Paddington.
- The feed looks about two hours ahead and is checked every two minutes.

## Tests

```sh
pip install pytest-homeassistant-custom-component
python -m pytest
```

Train data: National Rail Enquiries, via the Rail Data Marketplace. Line status: TfL.
