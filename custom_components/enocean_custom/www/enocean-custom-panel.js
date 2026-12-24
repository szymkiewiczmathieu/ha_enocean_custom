/* EnOcean Custom admin panel. No build step, dependencies, telemetry or remote assets. */
const TABS = ["devices", "nearby", "telegrams", "gateway"];
// "unconfigured" is still understood by filterEntries; the Devices tab no
// longer offers it because unconfigured transmitters live in the Add tab.
const FILTERS = ["all", "attention", "active", "silent"];
const MAX_TELEGRAMS = 100;
const MASKED = "••:••:••:••";
const ACTIVE_WINDOW_MS = 60 * 60 * 1000;
const SILENCE_WARNING_MS = 6 * 60 * 60 * 1000;
const SILENCE_CRITICAL_MS = 24 * 60 * 60 * 1000;
const CLOCK_TICK_MS = 1000;
const REFRESH_MS = 30000;
// While the Add tab is open the snapshot is read more often, so a device
// that was just used shows up within a couple of seconds. Reads only.
const ADD_REFRESH_MS = 2000;
// The Add tab goes back to the usual pace when nobody touched it for this
// long, so a tab left open does not keep reading every two seconds.
const ADD_FAST_WINDOW_MS = 10 * 60 * 1000;
const ACTIVITY_SAMPLE_LIMIT = 120;
// The activity chart is built from one counter reading every half minute,
// whatever the tab reads for its own needs.
const ACTIVITY_SAMPLE_MIN_MS = 25000;
// How long a redraw waits for a press in progress to be released.
const PRESS_GUARD_MS = 800;
const ACTIVITY_MINUTES = 30;
const INTEGRATION_PAGE = "/config/integrations/integration/enocean_custom";
const ADOPT_COMMAND = "enocean_custom/adopt";
const MAX_MESSAGE_LENGTH = 300;
const SENDER_ID = /^[0-9A-F]{2}(?::[0-9A-F]{2}){3}$/;
// Opaque handle the backend gives each nearby transmitter so one can be
// picked while its radio ID stays masked. It is not a radio ID.
const NEARBY_REF = /^[0-9a-f]{16}$/;
// Refusals the backend names by code; the panel words them in the user's language.
const REFUSAL_CODES = ["invalid_sender", "sender_not_observed", "sender_already_configured", "gateway_not_loaded"];
const KIND_ICONS = { rps: "rocker", "1bs": "contact", "4bs": "thermometer", vld: "socket", other: "radio" };

const STRINGS = {
  en: {
    "title": "EnOcean",
    "subtitle": "Your EnOcean devices at a glance",
    "action.add": "Add a device",
    "action.add.title": "Open the Add tab. Nothing is sent by radio.",
    "menu.open": "Open the Home Assistant menu",
    "privacy.show": "Show IDs",
    "privacy.hide": "Hide IDs",
    "privacy.masked": "masked",
    "privacy.visible": "visible",
    "privacy.title": "Change masking for this panel only. Nothing is persisted.",
    "privacy.aria": "{action}; currently {state}",
    "refresh": "Refresh panel",
    "refreshing": "Refreshing panel",
    "tabs.aria": "EnOcean panel sections",
    "tab.devices": "Devices",
    "tab.nearby": "Add",
    "tab.telegrams": "Telegrams",
    "tab.gateway": "Gateway",
    "error.snapshot": "Unable to read the EnOcean gateway.",
    "error.stream": "Unable to start the telegram stream.",
    "error.adopt": "Unable to prepare the adoption.",
    "refused.invalid_sender": "The sender must be a four-byte ID formatted AA:BB:CC:DD",
    "refused.sender_not_observed": "This transmitter is no longer in the passive inbox",
    "refused.sender_already_configured": "This transmitter is already configured",
    "refused.gateway_not_loaded": "The EnOcean gateway is not loaded",
    "notice.masked": "Sender IDs are masked. Select Show IDs, then Adopt again to pre-fill this transmitter's ID in the Add device form.",
    "loading.title": "Reading gateway health",
    "loading.text": "The local admin snapshot is loading.",
    "nodata.title": "EnOcean is not running",
    "nodata.text": "Home Assistant could not start the integration, most often because the dongle is unplugged or changed port. The integration page shows the error and lets you reload it.",
    "time.never": "Never observed",
    "time.now": "Just now",
    "time.ago": "{duration} ago",
    "unit.s": "{n}s",
    "unit.m": "{n}m",
    "unit.h": "{n}h",
    "unit.d": "{n}d",
    "fresh.never": "Never seen",
    "fresh.silent": "Silent for {duration}",
    "fresh.used": "Heard {ago}",
    "fresh.none.title": "No telegram observed",
    "packet.last": "Last message {ago}",
    "packet.none": "No message received yet",
    "packet.none.title": "No radio packet observed",
    "signal.0": "No measurement",
    "signal.1": "Weak",
    "signal.2": "Fair",
    "signal.3": "Good",
    "signal.4": "Excellent",
    "signal.aria": "{label} signal, {value}",
    "signal.none": "No signal measurement",
    "repeater.one": "via {n} repeater",
    "repeater.many": "via {n} repeaters",
    "hop.unknown": "hops —",
    "hop.direct": "direct",
    "hop.one": "{n} hop",
    "hop.many": "{n} hops",
    "channel.label": "Channel {n}",
    "channel.count": "{n} channels",
    "channel.list": "Channels of {name}",
    "state.unavailable": "Unavailable",
    "state.unknown": "Unknown",
    "state.last_known": "last known",
    "state.on": "On",
    "state.off": "Off",
    "state.open": "Open",
    "state.closed": "Closed",
    "state.opening": "Opening",
    "state.closing": "Closing",
    "state.tilt": "Tilted",
    "state.heat": "Heating",
    "state.idle": "Idle",
    "silence.actuator": "Not heard since the integration started. Actuators usually transmit only when an output changes.",
    "silence.other": "Not heard since the integration started.",
    "group.light": "Lights",
    "group.switch": "Switches & relays",
    "group.rocker": "Rockers & buttons",
    "group.cover": "Shutters",
    "group.binary_sensor": "Sensors & contacts",
    "group.climate": "Climate",
    "group.other": "Other devices",
    "group.unconfigured": "Unconfigured transmitters",
    "status.aria": "EnOcean status",
    "status.online": "Dongle connected",
    "status.offline": "Dongle not responding",
    "status.devices.none": "No device yet",
    "status.devices.one": "{n} device",
    "status.devices.many": "{n} devices",
    "status.attention.none": "all fine",
    "status.attention.one": "{n} to check",
    "status.attention.many": "{n} to check",
    "status.attention.show": "Show the devices to check",
    "search.label": "Search devices",
    "search.placeholder": "Search name, EEP, platform or ID",
    "filter.aria": "Filter devices",
    "filter.all": "All",
    "filter.attention": "To check",
    "filter.active": "Active",
    "filter.silent": "Silent",
    "results": "{shown} of {total} shown",
    "empty.filtered.title": "No matching device",
    "empty.filtered.text": "Try another search or choose the All filter.",
    "empty.attention.title": "Nothing to check",
    "empty.attention.text": "Every device was heard as expected.",
    "empty.devices.title": "No device yet",
    "empty.devices.text": "Add your first device: the Add tab shows what the dongle hears.",
    "devices.unconfigured.one": "{n} other EnOcean transmitter was heard nearby and is not configured.",
    "devices.unconfigured.many": "{n} other EnOcean transmitters were heard nearby and are not configured.",
    "devices.unconfigured.action": "See them in Add",
    "details": "Details",
    "details.aria": "Details for {name}",
    "packets.one": "{n} message",
    "packets.many": "{n} messages",
    "health.gateway_down": "The dongle is not responding, so this device cannot be heard. See the Gateway tab.",
    "health.silent_critical": "Silent for {duration}. Check its battery or solar cell and its distance to the dongle, then use it while watching this card.",
    "health.silent_warning": "Silent for {duration}, although it normally reports by itself. Check its battery or solar cell.",
    "health.never_periodic": "Not heard since the integration started. It should report by itself within the hour; if not, check its battery or solar cell.",
    "health.weak_signal": "Weak signal: messages may get lost. Move the dongle (a USB extension cable helps) or add a repeater.",
    "health.never_actuator": "Not heard since the integration started. Normal for a relay or a plug: it only transmits when it switches.",
    "health.never_event": "Not used since the integration started.",
    "add.intro.title": "Add a device",
    "add.intro.step1": "Use the device: press its button, open the window, or press its learn button.",
    "add.intro.step2": "It shows up below. Press again: its counter goes up, so it is the right one.",
    "add.intro.step3": "Select Add this device, then Add device on the page that opens: its ID is already filled in.",
    "add.listening": "Listening",
    "add.offline": "The dongle is not responding: nothing can be heard for now.",
    "add.since.none": "No radio message received since you opened this tab",
    "add.since.one": "{n} radio message received since you opened this tab",
    "add.since.many": "{n} radio messages received since you opened this tab",
    "add.restart": "Start over",
    "add.restart.title": "Forget what was heard so far and count again from now.",
    "add.live.title": "Heard just now",
    "add.live.empty.title": "Nothing heard yet",
    "add.live.empty.text": "Use the device you want to add. If nothing shows up, bring it closer to the dongle or check its battery.",
    "add.live.aria": "Transmitters heard since this tab was opened",
    "add.card.new": "New device",
    "add.card.known": "Already added",
    "add.card.known.text": "This device is already set up. Nothing to add.",
    "add.card.count.one": "{n} message just now",
    "add.card.count.many": "{n} messages just now",
    "add.card.total.one": "{n} message heard",
    "add.card.total.many": "{n} messages heard",
    "add.card.add": "Add this device",
    "add.card.add.aria": "Add device {n}",
    "add.card.add.title": "Open the Add device form with this device pre-filled. Nothing is sent by radio.",
    "add.card.pairing": "It sent a pairing request. A relay or a plug is added by pairing it: see Other ways to add below.",
    "add.card.weak": "Weak signal: this transmitter is far away, possibly a neighbour's.",
    "add.kind.rps": "Sends like a wall switch, a remote or a window handle",
    "add.kind.1bs": "Sends like a door or window contact",
    "add.kind.4bs": "Sends like a sensor (temperature, presence, light…)",
    "add.kind.vld": "Sends like a relay, a plug or another module that reports its state",
    "add.kind.other": "Unidentified kind of transmitter",
    "add.short.rps": "Switch, remote or handle",
    "add.short.1bs": "Door or window contact",
    "add.short.4bs": "Sensor",
    "add.short.vld": "Relay, plug or module",
    "add.short.other": "Transmitter",
    "add.older.one": "{n} other transmitter heard earlier",
    "add.older.many": "{n} other transmitters heard earlier",
    "add.older.hint": "Often devices of a neighbour. Strongest signal first.",
    "add.other.title": "Other ways to add",
    "add.other.pair.title": "A relay, a dimmer or a plug",
    "add.other.pair.text": "It does not transmit when you press it: it has to be paired. On the integration page choose Configure, then Add a device.",
    "add.other.id.title": "You know its ID or have its QR code",
    "add.other.id.text": "On the integration page choose Add device and type the ID printed on it.",
    "add.other.open": "Open the integration page",
    "add.other.open.title": "Navigation only. No radio listening is started.",
    "add.announce.one": "{n} new device heard",
    "add.announce.many": "{n} new devices heard",
    "stream.title": "Live telegram stream",
    "stream.receiving": "Receiving",
    "stream.starting": "Starting",
    "stream.stopped": "Stopped",
    "stream.subtitle.on": "Live · memory only · newest {max} · {ids}",
    "stream.subtitle.off": "Off by default · memory only · newest {max} · {ids}",
    "stream.ids.masked": "IDs masked",
    "stream.ids.visible": "IDs visible for this session",
    "stream.lines": "{n} / {max} lines",
    "stream.clear": "Clear",
    "stream.start": "Start stream",
    "stream.stop": "Stop stream",
    "stream.starting.button": "Starting…",
    "stream.empty.on.title": "Listening for radio traffic",
    "stream.empty.on.text": "New decoded telegrams will fade in here.",
    "stream.empty.off.title": "The live stream is stopped",
    "stream.empty.off.text": "Start the stream explicitly to record up to {max} telegrams in memory.",
    "stream.list": "Decoded telegrams, newest first",
    "telegram.default": "Radio telegram",
    "telegram.simulated": "SIMULATED",
    "telegram.no_eep": "EEP not declared",
    "telegram.redacted": "Data redacted",
    "telegram.empty": "No payload",
    "gateway.health": "Gateway health",
    "gateway.title": "Gateway",
    "gateway.online": "Online",
    "gateway.attention": "Attention needed",
    "gateway.healthy": "Serial worker alive · radio reception available",
    "gateway.radio.ok": "Radio available",
    "gateway.radio.down": "Radio unavailable",
    "gateway.worker.alive": "worker alive",
    "gateway.worker.stopped": "worker stopped",
    "metric.entries": "radio entries",
    "metric.entries.detail": "{configured} configured · {nearby} nearby",
    "metric.active": "Active < 1 hour",
    "metric.active.detail": "recently observed",
    "metric.packets": "Packets received",
    "metric.packets.detail": "gateway counter",
    "metric.signal": "{label} · average signal",
    "metric.signal.detail": "observed transmitters",
    "chart.aria": "Radio activity over the last 30 minutes",
    "chart.heading": "Packets / min · last 30 min",
    "chart.ready": "client samples",
    "chart.collecting": "collecting…",
    "chart.label": "Packets per minute, 30 client-side buckets; latest {value}",
    "chart.title": "Estimated from the received-packet counter at each refresh; gaps assume a uniform rate.",
    "chart.bar": "{minutes} min ago: {value} packets/min",
    "gateway.serial": "Serial gateway",
    "gateway.availability": "Availability",
    "gateway.available": "Available",
    "gateway.unavailable": "Unavailable",
    "gateway.worker": "Worker",
    "gateway.running": "Running",
    "gateway.stopped": "Stopped",
    "gateway.base_id": "Base ID",
    "gateway.application": "Application",
    "gateway.api": "API",
    "gateway.chip": "Chip version",
    "gateway.description": "Description",
    "gateway.not_read": "Not read",
    "gateway.radio": "Radio diagnostics",
    "gateway.repeater": "Repeater",
    "gateway.repeater.value": "{state}, level {level}",
    "gateway.on": "On",
    "gateway.off": "Off",
    "gateway.received": "Received packets",
    "gateway.last_packet": "Last packet",
    "gateway.last_error": "Last error",
    "gateway.none": "None",
    "gateway.simulation": "Simulated telegrams",
    "gateway.simulation.on": "Opt-in enabled",
    "gateway.simulation.off": "Disabled",
    "gateway.buffer": "Stream buffer",
    "gateway.note": "Chip identifiers and the serial path are deliberately omitted. The Base ID is visible only to administrators and masked by default.",
    "gateway.down.title": "What to check",
    "gateway.down.text": "Check that the dongle is plugged in, then reload the integration. Home Assistant reconnects by itself when the port comes back.",
  },
  fr: {
    "title": "EnOcean",
    "subtitle": "Vos appareils EnOcean en un coup d'œil",
    "action.add": "Ajouter un appareil",
    "action.add.title": "Ouvrir l'onglet Ajouter. Rien n'est émis par radio.",
    "menu.open": "Ouvrir le menu de Home Assistant",
    "privacy.show": "Afficher les ID",
    "privacy.hide": "Masquer les ID",
    "privacy.masked": "masqués",
    "privacy.visible": "visibles",
    "privacy.title": "Change le masquage pour ce panneau seulement. Rien n'est enregistré.",
    "privacy.aria": "{action} ; actuellement {state}",
    "refresh": "Actualiser le panneau",
    "refreshing": "Actualisation en cours",
    "tabs.aria": "Sections du panneau EnOcean",
    "tab.devices": "Appareils",
    "tab.nearby": "Ajouter",
    "tab.telegrams": "Télégrammes",
    "tab.gateway": "Passerelle",
    "error.snapshot": "Impossible de lire la passerelle EnOcean.",
    "error.stream": "Impossible de démarrer le flux de télégrammes.",
    "error.adopt": "Impossible de préparer l'ajout.",
    "refused.invalid_sender": "L'ID doit comporter quatre octets au format AA:BB:CC:DD.",
    "refused.sender_not_observed": "Cet appareil n'est plus dans la liste des émetteurs entendus. Actionnez-le de nouveau.",
    "refused.sender_already_configured": "Cet appareil est déjà configuré.",
    "refused.gateway_not_loaded": "La passerelle EnOcean n'est pas chargée.",
    "notice.masked": "Les ID sont masqués. Choisissez Afficher les ID, puis ajoutez de nouveau l'appareil pour préremplir son ID.",
    "loading.title": "Lecture de l'état de la passerelle",
    "loading.text": "Chargement des données locales.",
    "nodata.title": "EnOcean n'est pas démarré",
    "nodata.text": "Home Assistant n'a pas pu démarrer l'intégration, le plus souvent parce que le dongle est débranché ou a changé de port. La page de l'intégration affiche l'erreur et permet de la recharger.",
    "time.never": "Jamais entendu",
    "time.now": "À l'instant",
    "time.ago": "il y a {duration}",
    "unit.s": "{n} s",
    "unit.m": "{n} min",
    "unit.h": "{n} h",
    "unit.d": "{n} j",
    "fresh.never": "Jamais entendu",
    "fresh.silent": "Silencieux depuis {duration}",
    "fresh.used": "Entendu {ago}",
    "fresh.none.title": "Aucun télégramme reçu",
    "packet.last": "Dernier message {ago}",
    "packet.none": "Aucun message reçu pour l'instant",
    "packet.none.title": "Aucun message radio reçu",
    "signal.0": "Pas de mesure",
    "signal.1": "Faible",
    "signal.2": "Correct",
    "signal.3": "Bon",
    "signal.4": "Excellent",
    "signal.aria": "Signal {label}, {value}",
    "signal.none": "Pas de mesure du signal",
    "repeater.one": "via {n} répéteur",
    "repeater.many": "via {n} répéteurs",
    "hop.unknown": "sauts —",
    "hop.direct": "direct",
    "hop.one": "{n} saut",
    "hop.many": "{n} sauts",
    "channel.label": "Canal {n}",
    "channel.count": "{n} canaux",
    "channel.list": "Canaux de {name}",
    "state.unavailable": "Indisponible",
    "state.unknown": "Inconnu",
    "state.last_known": "dernière valeur connue",
    "state.on": "Allumé",
    "state.off": "Éteint",
    "state.open": "Ouvert",
    "state.closed": "Fermé",
    "state.opening": "Ouverture",
    "state.closing": "Fermeture",
    "state.tilt": "Entrebâillée",
    "state.heat": "Chauffe",
    "state.idle": "Au repos",
    "silence.actuator": "Pas entendu depuis le démarrage de l'intégration. Les actionneurs n'émettent en général que lorsqu'une sortie change.",
    "silence.other": "Pas entendu depuis le démarrage de l'intégration.",
    "group.light": "Éclairages",
    "group.switch": "Relais et prises",
    "group.rocker": "Interrupteurs et boutons",
    "group.cover": "Volets",
    "group.binary_sensor": "Capteurs et contacts",
    "group.climate": "Chauffage",
    "group.other": "Autres appareils",
    "group.unconfigured": "Émetteurs non configurés",
    "status.aria": "État EnOcean",
    "status.online": "Dongle connecté",
    "status.offline": "Le dongle ne répond pas",
    "status.devices.none": "Aucun appareil pour l'instant",
    "status.devices.one": "{n} appareil",
    "status.devices.many": "{n} appareils",
    "status.attention.none": "tout va bien",
    "status.attention.one": "{n} à surveiller",
    "status.attention.many": "{n} à surveiller",
    "status.attention.show": "Afficher les appareils à surveiller",
    "search.label": "Rechercher un appareil",
    "search.placeholder": "Nom, EEP, type ou ID",
    "filter.aria": "Filtrer les appareils",
    "filter.all": "Tous",
    "filter.attention": "À surveiller",
    "filter.active": "Actifs",
    "filter.silent": "Silencieux",
    "results": "{shown} sur {total} affichés",
    "empty.filtered.title": "Aucun appareil ne correspond",
    "empty.filtered.text": "Essayez une autre recherche ou le filtre Tous.",
    "empty.attention.title": "Rien à surveiller",
    "empty.attention.text": "Tous les appareils ont été entendus comme prévu.",
    "empty.devices.title": "Aucun appareil pour l'instant",
    "empty.devices.text": "Ajoutez votre premier appareil : l'onglet Ajouter montre ce que le dongle entend.",
    "devices.unconfigured.one": "{n} autre émetteur EnOcean a été entendu à proximité et n'est pas configuré.",
    "devices.unconfigured.many": "{n} autres émetteurs EnOcean ont été entendus à proximité et ne sont pas configurés.",
    "devices.unconfigured.action": "Les voir dans Ajouter",
    "details": "Détails",
    "details.aria": "Détails de {name}",
    "packets.one": "{n} message",
    "packets.many": "{n} messages",
    "health.gateway_down": "Le dongle ne répond pas : cet appareil ne peut pas être entendu. Voir l'onglet Passerelle.",
    "health.silent_critical": "Silencieux depuis {duration}. Vérifiez sa pile ou sa cellule solaire et sa distance au dongle, puis actionnez-le en regardant cette carte.",
    "health.silent_warning": "Silencieux depuis {duration}, alors qu'il émet d'habitude de lui-même. Vérifiez sa pile ou sa cellule solaire.",
    "health.never_periodic": "Pas entendu depuis le démarrage de l'intégration. Il devrait émettre de lui-même dans l'heure ; sinon, vérifiez sa pile ou sa cellule solaire.",
    "health.weak_signal": "Signal faible : des messages peuvent se perdre. Déplacez le dongle (une rallonge USB aide) ou ajoutez un répéteur.",
    "health.never_actuator": "Pas entendu depuis le démarrage de l'intégration. Normal pour un relais ou une prise : il n'émet que lorsqu'il commute.",
    "health.never_event": "Pas utilisé depuis le démarrage de l'intégration.",
    "add.intro.title": "Ajouter un appareil",
    "add.intro.step1": "Actionnez l'appareil : son bouton, la fenêtre, ou son bouton d'apprentissage.",
    "add.intro.step2": "Il apparaît ci-dessous. Appuyez encore : son compteur monte, c'est bien lui.",
    "add.intro.step3": "Touchez Ajouter cet appareil, puis Ajouter un appareil sur la page qui s'ouvre : son ID est déjà rempli.",
    "add.listening": "En écoute",
    "add.offline": "Le dongle ne répond pas : rien ne peut être entendu pour l'instant.",
    "add.since.none": "Aucun message radio reçu depuis l'ouverture",
    "add.since.one": "{n} message radio reçu depuis l'ouverture",
    "add.since.many": "{n} messages radio reçus depuis l'ouverture",
    "add.restart": "Recommencer",
    "add.restart.title": "Oublier ce qui a été entendu et recompter à partir de maintenant.",
    "add.live.title": "Entendus à l'instant",
    "add.live.empty.title": "Rien entendu pour l'instant",
    "add.live.empty.text": "Actionnez l'appareil à ajouter. Si rien n'apparaît, rapprochez-le du dongle ou vérifiez sa pile.",
    "add.live.aria": "Émetteurs entendus depuis l'ouverture de cet onglet",
    "add.card.new": "Nouvel appareil",
    "add.card.known": "Déjà ajouté",
    "add.card.known.text": "Cet appareil est déjà configuré. Rien à ajouter.",
    "add.card.count.one": "{n} message à l'instant",
    "add.card.count.many": "{n} messages à l'instant",
    "add.card.total.one": "{n} message entendu",
    "add.card.total.many": "{n} messages entendus",
    "add.card.add": "Ajouter cet appareil",
    "add.card.add.aria": "Ajouter l'appareil {n}",
    "add.card.add.title": "Ouvre le formulaire d'ajout avec cet appareil prérempli. Rien n'est émis par radio.",
    "add.card.pairing": "Il a envoyé une demande d'appairage. Un relais ou une prise s'ajoute en l'appairant : voir Autres façons d'ajouter plus bas.",
    "add.card.weak": "Signal faible : cet émetteur est loin, peut-être chez un voisin.",
    "add.kind.rps": "Émet comme un interrupteur, une télécommande ou une poignée de fenêtre",
    "add.kind.1bs": "Émet comme un contact de porte ou de fenêtre",
    "add.kind.4bs": "Émet comme un capteur (température, présence, luminosité…)",
    "add.kind.vld": "Émet comme un relais, une prise ou un autre module qui signale son état",
    "add.kind.other": "Type d'émetteur non identifié",
    "add.short.rps": "Interrupteur, télécommande ou poignée",
    "add.short.1bs": "Contact de porte ou de fenêtre",
    "add.short.4bs": "Capteur",
    "add.short.vld": "Relais, prise ou module",
    "add.short.other": "Émetteur",
    "add.older.one": "{n} autre émetteur entendu auparavant",
    "add.older.many": "{n} autres émetteurs entendus auparavant",
    "add.older.hint": "Souvent des appareils du voisinage. Signal le plus fort en premier.",
    "add.other.title": "Autres façons d'ajouter",
    "add.other.pair.title": "Un relais, un variateur ou une prise",
    "add.other.pair.text": "Il n'émet pas quand on appuie dessus : il faut l'appairer. Sur la page de l'intégration, choisissez Configurer, puis Ajouter un appareil.",
    "add.other.id.title": "Vous connaissez son ID ou avez son code QR",
    "add.other.id.text": "Sur la page de l'intégration, choisissez Ajouter un appareil et saisissez l'ID imprimé dessus.",
    "add.other.open": "Ouvrir la page de l'intégration",
    "add.other.open.title": "Simple navigation. Aucune écoute radio n'est lancée.",
    "add.announce.one": "{n} nouvel appareil entendu",
    "add.announce.many": "{n} nouveaux appareils entendus",
    "stream.title": "Télégrammes en direct",
    "stream.receiving": "En réception",
    "stream.starting": "Démarrage",
    "stream.stopped": "Arrêté",
    "stream.subtitle.on": "En direct · en mémoire seulement · {max} derniers · {ids}",
    "stream.subtitle.off": "Arrêté par défaut · en mémoire seulement · {max} derniers · {ids}",
    "stream.ids.masked": "ID masqués",
    "stream.ids.visible": "ID visibles pour cette session",
    "stream.lines": "{n} / {max} lignes",
    "stream.clear": "Effacer",
    "stream.start": "Démarrer le flux",
    "stream.stop": "Arrêter le flux",
    "stream.starting.button": "Démarrage…",
    "stream.empty.on.title": "À l'écoute du trafic radio",
    "stream.empty.on.text": "Les télégrammes décodés apparaîtront ici.",
    "stream.empty.off.title": "Le flux en direct est arrêté",
    "stream.empty.off.text": "Démarrez le flux pour garder jusqu'à {max} télégrammes en mémoire.",
    "stream.list": "Télégrammes décodés, le plus récent en premier",
    "telegram.default": "Télégramme radio",
    "telegram.simulated": "SIMULÉ",
    "telegram.no_eep": "EEP non déclaré",
    "telegram.redacted": "Données masquées",
    "telegram.empty": "Sans données",
    "gateway.health": "État de la passerelle",
    "gateway.title": "Passerelle",
    "gateway.online": "En ligne",
    "gateway.attention": "À vérifier",
    "gateway.healthy": "Liaison série active · réception radio disponible",
    "gateway.radio.ok": "Radio disponible",
    "gateway.radio.down": "Radio indisponible",
    "gateway.worker.alive": "liaison série active",
    "gateway.worker.stopped": "liaison série arrêtée",
    "metric.entries": "émetteurs connus",
    "metric.entries.detail": "{configured} configurés · {nearby} à proximité",
    "metric.active": "Actifs < 1 heure",
    "metric.active.detail": "entendus récemment",
    "metric.packets": "Messages reçus",
    "metric.packets.detail": "compteur de la passerelle",
    "metric.signal": "{label} · signal moyen",
    "metric.signal.detail": "émetteurs entendus",
    "chart.aria": "Activité radio des 30 dernières minutes",
    "chart.heading": "Messages / min · 30 dernières min",
    "chart.ready": "mesuré dans ce navigateur",
    "chart.collecting": "mesure en cours…",
    "chart.label": "Messages par minute, 30 intervalles mesurés dans le navigateur ; dernier : {value}",
    "chart.title": "Estimé à partir du compteur de messages reçus à chaque actualisation ; débit supposé uniforme entre deux relevés.",
    "chart.bar": "Il y a {minutes} min : {value} messages/min",
    "gateway.serial": "Passerelle série",
    "gateway.availability": "Disponibilité",
    "gateway.available": "Disponible",
    "gateway.unavailable": "Indisponible",
    "gateway.worker": "Liaison série",
    "gateway.running": "Active",
    "gateway.stopped": "Arrêtée",
    "gateway.base_id": "Base ID",
    "gateway.application": "Application",
    "gateway.api": "API",
    "gateway.chip": "Version de la puce",
    "gateway.description": "Description",
    "gateway.not_read": "Non lu",
    "gateway.radio": "Diagnostic radio",
    "gateway.repeater": "Répéteur",
    "gateway.repeater.value": "{state}, niveau {level}",
    "gateway.on": "Activé",
    "gateway.off": "Désactivé",
    "gateway.received": "Messages reçus",
    "gateway.last_packet": "Dernier message",
    "gateway.last_error": "Dernière erreur",
    "gateway.none": "Aucune",
    "gateway.simulation": "Télégrammes simulés",
    "gateway.simulation.on": "Autorisés",
    "gateway.simulation.off": "Désactivés",
    "gateway.buffer": "Tampon du flux",
    "gateway.note": "Les identifiants de la puce et le chemin série sont volontairement omis. Le Base ID n'est visible que des administrateurs et masqué par défaut.",
    "gateway.down.title": "Que vérifier",
    "gateway.down.text": "Vérifiez que le dongle est branché, puis rechargez l'intégration. Home Assistant se reconnecte de lui-même quand le port revient.",
  },
};

// English is the reference and the fallback: a key missing from another
// language, or a language without a table, reads in English.
function panelLanguage(hass) {
  const raw = hass && ((hass.locale && hass.locale.language) || hass.language);
  const base = typeof raw === "string" ? raw.toLowerCase().split(/[-_]/)[0] : "";
  return Object.prototype.hasOwnProperty.call(STRINGS, base) ? base : "en";
}

function translator(language) {
  const table = Object.prototype.hasOwnProperty.call(STRINGS, language) ? STRINGS[language] : STRINGS.en;
  const translate = (key, values) => {
    const template = Object.prototype.hasOwnProperty.call(table, key) ? table[key] : STRINGS.en[key];
    if (typeof template !== "string") return key;
    if (!values) return template;
    return template.replace(/\{(\w+)\}/g, (match, name) => (
      Object.prototype.hasOwnProperty.call(values, name) ? String(values[name]) : match
    ));
  };
  translate.language = table === STRINGS.en ? "en" : language;
  return translate;
}

const EN = translator("en");

// `key.none` words an empty count when the language table has it; French
// counts zero as singular. `values.n` may carry the number already formatted.
function plural(t, key, count, values) {
  const single = count === 1 || (count === 0 && t.language === "fr");
  const form = count === 0 && t(`${key}.none`) !== `${key}.none` ? "none" : single ? "one" : "many";
  return t(`${key}.${form}`, { n: count, ...(values || {}) });
}

const GROUP_ORDER = ["light", "switch", "cover", "climate", "binary_sensor", "rocker", "other", "unconfigured"];

const ICON_PATHS = {
  light: "M9 21h6v-1H9v1Zm3-20a7 7 0 0 0-4 12.74V17h8v-3.26A7 7 0 0 0 12 1Zm2 12.2V15h-4v-1.8A5 5 0 1 1 14 13.2Z",
  socket: "M6 2h12v20H6V2Zm2 2v16h8V4H8Zm2 3h1v5h-1V7Zm3 0h1v5h-1V7Zm-4 8h6v2H9v-2Z",
  rocker: "M4 3h16v18H4V3Zm2 2v14h12V5H6Zm6 2 4 5H8l4-5Zm0 10-4-5h8l-4 5Z",
  cover: "M5 3h14v2H5V3Zm0 4h14v2H5V7Zm0 4h14v2H5v-2Zm0 4h14v2H5v-2Zm2 4h10v2H7v-2Z",
  contact: "M4 3h16v18H4V3Zm2 2v14h5V5H6Zm7 0v14h5V5h-5Z",
  thermometer: "M15 13.26V5a3 3 0 0 0-6 0v8.26a5 5 0 1 0 6 0ZM12 4a1 1 0 0 1 1 1v9.1l.55.35a3 3 0 1 1-3.1 0L11 14.1V5a1 1 0 0 1 1-1Z",
  climate: "M5 4h14a2 2 0 0 1 2 2v13h-2v2h-2v-2H7v2H5v-2H3V6a2 2 0 0 1 2-2Zm0 2v11h14V6H5Zm2 2h2v7H7V8Zm4 0h2v7h-2V8Zm4 0h2v7h-2V8Z",
  radio: "M11 2h2v8.27a4 4 0 1 1-2 0V2Zm1 12a2 2 0 1 0 0 4 2 2 0 0 0 0-4ZM5.64 5.64 4.22 4.22a11 11 0 0 0 0 15.56l1.42-1.42a9 9 0 0 1 0-12.72Zm12.72 0a9 9 0 0 1 0 12.72l1.42 1.42a11 11 0 0 0 0-15.56l-1.42 1.42ZM8.46 8.46 7.05 7.05a7 7 0 0 0 0 9.9l1.41-1.41a5 5 0 0 1 0-7.08Zm7.08 0a5 5 0 0 1 0 7.08l1.41 1.41a7 7 0 0 0 0-9.9l-1.41 1.41Z",
  gateway: "M12 2a3 3 0 0 0-1 5.83V11H7a3 3 0 0 0-3 3v7h2v-7a1 1 0 0 1 1-1h4v2.18a3 3 0 1 0 2 0V13h4a1 1 0 0 1 1 1v7h2v-7a3 3 0 0 0-3-3h-4V7.83A3 3 0 0 0 12 2Zm0 2a1 1 0 1 1 0 2 1 1 0 0 1 0-2Zm0 14a1 1 0 1 1 0 2 1 1 0 0 1 0-2Z",
  search: "M9.5 3a6.5 6.5 0 1 0 3.98 11.65L19.85 21 21 19.85l-6.35-6.37A6.5 6.5 0 0 0 9.5 3Zm0 2a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9Z",
  devices: "M4 4h7v7H4V4Zm9 0h7v7h-7V4ZM4 13h7v7H4v-7Zm9 0h7v7h-7v-7ZM6 6v3h3V6H6Zm9 0v3h3V6h-3ZM6 15v3h3v-3H6Zm9 0v3h3v-3h-3Z",
  nearby: "M11 5h2v6h6v2h-6v6h-2v-6H5v-2h6V5Z",
  telegrams: "M3 5h18v14H3V5Zm2 2v10h14V7H5Zm2 2h7v2H7V9Zm0 4h10v2H7v-2Z",
  activity: "M2 12h4l2-7 4 14 3-10 2 3h5v2h-6.2l-.8-1.2L12 22 8 8l-1 3-1 3H2v-2Z",
  packets: "M4 17h3v4H4v-4Zm6-5h3v9h-3v-9Zm6-4h3v13h-3V8ZM3 3h18v2H3V3Z",
  signal: "M4 16h3v5H4v-5Zm5-4h3v9H9v-9Zm5-4h3v13h-3V8Zm5-5h2v18h-2V3Z",
  eye: "M12 5c5.5 0 9.5 5.25 10 7-.5 1.75-4.5 7-10 7S2.5 13.75 2 12c.5-1.75 4.5-7 10-7Zm0 2C8 7 5.2 10.1 4.1 12 5.2 13.9 8 17 12 17s6.8-3.1 7.9-5C18.8 10.1 16 7 12 7Zm0 2a3 3 0 1 1 0 6 3 3 0 0 1 0-6Zm0 2a1 1 0 1 0 0 2 1 1 0 0 0 0-2Z",
  eyeOff: "m3.3 2 18 18-1.4 1.4-3-3A12.7 12.7 0 0 1 12 19c-5.5 0-9.5-5.25-10-7a16.7 16.7 0 0 1 4.1-5.6L1.9 3.3 3.3 2ZM12 5c5.5 0 9.5 5.25 10 7a16.4 16.4 0 0 1-3.2 4.7l-1.5-1.4c1.1-1.1 2-2.4 2.6-3.3C18.8 10.1 16 7 12 7c-.7 0-1.4.1-2 .3L8.4 5.7c1.1-.4 2.3-.7 3.6-.7ZM4.1 12c.6-1 1.4-2.2 2.5-3.2l1.6 1.6a4 4 0 0 0 5.4 5.4l1.4 1.4c-.9.5-1.9.8-3 .8-4 0-6.8-3.1-7.9-5Z",
  refresh: "M17.65 6.35A8 8 0 1 0 19.73 14h-2.08a6 6 0 1 1-1.23-6.42L13 11h8V3l-3.35 3.35Z",
  simulated: "M9 2h6v2h-1v5.2l5.4 9.35A2.3 2.3 0 0 1 17.4 22H6.6a2.3 2.3 0 0 1-2-3.45L10 9.2V4H9V2Zm3 8.45L8.1 16h7.8L12 10.45ZM7 18l-.6 1h11.2l-.6-1H7Z",
  menu: "M3 6h18v2H3V6Zm0 5h18v2H3v-2Zm0 5h18v2H3v-2Z",
  plus: "M11 5h2v6h6v2h-6v6h-2v-6H5v-2h6V5Z",
  check: "M9.2 16.2 4.8 11.8l-1.4 1.4 5.8 5.8L21 7.2l-1.4-1.4L9.2 16.2Z",
  alert: "M12 2 1 21h22L12 2Zm0 4.2 7.5 12.8h-15L12 6.2ZM11 10h2v5h-2v-5Zm0 6h2v2h-2v-2Z",
};

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = String(text);
  if (className) element.className = className;
  return element;
}

function icon(name, className = "icon") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", className);
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICON_PATHS[name] || ICON_PATHS.radio);
  path.setAttribute("fill", "currentColor");
  path.setAttribute("fill-rule", "evenodd");
  svg.append(path);
  return svg;
}

// A revealed sender is exactly four colon-separated hex bytes. The masked
// placeholder, an empty value or anything else is never sent to the backend.
function adoptableSender(value) {
  return typeof value === "string" && SENDER_ID.test(value) ? value : null;
}

// A reference is exactly what the backend hands out; anything else, a sender
// ID included, is never sent back as one.
function adoptableReference(value) {
  return typeof value === "string" && NEARBY_REF.test(value) ? value : null;
}

// Backend and websocket errors are shown as bounded plain text.
function panelMessage(error, fallback) {
  const message = error && typeof error.message === "string" ? error.message.trim() : "";
  if (!message) return fallback;
  return message.length > MAX_MESSAGE_LENGTH
    ? `${message.slice(0, MAX_MESSAGE_LENGTH - 1)}…`
    : message;
}

// A refusal the backend names by code reads in the user's language; any
// other error keeps the backend's own bounded text.
function refusalMessage(error, fallback, t = EN) {
  const code = error && typeof error.code === "string" ? error.code : "";
  if (REFUSAL_CODES.includes(code)) return t(`refused.${code}`);
  return panelMessage(error, fallback);
}

function parsedTime(value) {
  if (value === null || value === undefined || value === "") return null;
  const parsed = new Date(value).valueOf();
  return Number.isFinite(parsed) ? parsed : null;
}

function ageMilliseconds(value, now = Date.now()) {
  const parsed = parsedTime(value);
  return parsed === null ? null : Math.max(0, now - parsed);
}

function time(value, t = EN, locale) {
  if (!value) return t("time.never");
  const parsed = new Date(value);
  return Number.isNaN(parsed.valueOf()) ? String(value) : parsed.toLocaleString(locale);
}

function compactDuration(milliseconds, t = EN) {
  if (milliseconds < 60000) return t("unit.s", { n: Math.max(1, Math.floor(milliseconds / 1000)) });
  if (milliseconds < 3600000) return t("unit.m", { n: Math.floor(milliseconds / 60000) });
  if (milliseconds < 86400000) return t("unit.h", { n: Math.floor(milliseconds / 3600000) });
  return t("unit.d", { n: Math.floor(milliseconds / 86400000) });
}

function relativeTime(value, now = Date.now(), t = EN) {
  const age = ageMilliseconds(value, now);
  if (age === null) return t("time.never");
  if (age < 1000) return t("time.now");
  return t("time.ago", { duration: compactDuration(age, t) });
}

function freshness(value, now = Date.now(), t = EN) {
  const age = ageMilliseconds(value, now);
  if (age === null) {
    return { text: t("fresh.never"), tone: "critical", active: false, silent: true };
  }
  const active = age < ACTIVE_WINDOW_MS;
  const tone = age >= SILENCE_CRITICAL_MS
    ? "critical"
    : age >= SILENCE_WARNING_MS
      ? "warning"
      : "fresh";
  const text = age < 60000
    ? t("time.now")
    : age >= SILENCE_WARNING_MS
      ? t("fresh.silent", { duration: compactDuration(age, t) })
      : relativeTime(value, now, t);
  return { text, tone, active, silent: !active };
}

function deviceAccent(device, now = Date.now()) {
  if (device.available === false) return "critical";
  // An actuator that has not transmitted since start-up is normal (it reports
  // on change only), so it is not flagged red like a silent sensor.
  if (device.configured && isActuator(device) && parsedTime(device.last_seen) === null) {
    return "neutral";
  }
  const tone = freshness(device.last_seen, now).tone;
  return tone === "critical" || tone === "warning" ? tone : "neutral";
}

function rssi(value) {
  return typeof value === "number" && Number.isFinite(value)
    ? `${String(value).replace("-", "−")} dBm`
    : "—";
}

// Four-bar radio scale: >= -60 excellent, -61..-72 good, -73..-85 fair,
// <= -86 weak. These are presentation thresholds, not link-quality guarantees.
function signalLevel(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return 0;
  if (value >= -60) return 4;
  if (value >= -72) return 3;
  if (value >= -85) return 2;
  return 1;
}

function signalTone(value) {
  const level = signalLevel(value);
  if (level >= 3) return "good";
  if (level === 2) return "warning";
  if (level === 1) return "critical";
  return "unknown";
}

function signalLabel(value, t = EN) {
  return t(`signal.${signalLevel(value)}`);
}

function repeaterLabel(value, t = EN) {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) return null;
  return plural(t, "repeater", value);
}

function telegramHopLabel(value, t = EN) {
  if (typeof value !== "number" || !Number.isFinite(value)) return t("hop.unknown");
  if (value === 0) return t("hop.direct");
  return plural(t, "hop", value);
}

function averageRssi(rows) {
  const values = rows
    .map((row) => row.last_rssi_dbm)
    .filter((value) => typeof value === "number" && Number.isFinite(value));
  if (!values.length) return null;
  return Math.round(values.reduce((total, value) => total + value, 0) / values.length);
}

function rorgName(value) {
  const rorg = String(value || "").toUpperCase();
  return { "0XF6": "RPS", "0XD5": "1BS", "0XA5": "4BS", "0XD2": "VLD" }[rorg] || "Other";
}

// What a transmitter that is not configured yet most likely is, from the
// telegram families it was heard using. A hint for a person, never a profile:
// nothing is inferred, stored or pre-selected from it.
function transmitterKind(rorgs) {
  const names = (Array.isArray(rorgs) ? rorgs : []).map(rorgName);
  for (const [family, kind] of [["VLD", "vld"], ["4BS", "4bs"], ["1BS", "1bs"], ["RPS", "rps"]]) {
    if (names.includes(family)) return kind;
  }
  return "other";
}

// A module that sent a UTE teach-in request is asking to be paired.
function asksForPairing(rorgs) {
  return (Array.isArray(rorgs) ? rorgs : []).some((rorg) => String(rorg).toUpperCase() === "0XD4");
}

function primaryPlatform(platforms) {
  const values = Array.isArray(platforms) ? platforms : [];
  for (const platform of ["cover", "climate", "light", "switch", "binary_sensor", "sensor"]) {
    if (values.includes(platform)) return platform;
  }
  return "other";
}

function deviceIcon(platforms, eep, deviceClass) {
  const platform = primaryPlatform(platforms);
  const declared = typeof eep === "string" ? eep.toUpperCase() : "";
  if (["A5-02-", "A5-04-", "A5-10-"].some((prefix) => declared.startsWith(prefix))) {
    return "thermometer";
  }
  if (["D5-00-", "F6-10-", "A5-14-"].some((prefix) => declared.startsWith(prefix))) {
    return "contact";
  }
  if (declared.startsWith("F6-02-")) return "rocker";
  if (declared.startsWith("D2-05-")) return "cover";
  if (declared.startsWith("D2-01-")) return platform === "light" ? "light" : "socket";
  if (platform === "climate") return "climate";
  if (platform === "light") return "light";
  if (platform === "switch") return "socket";
  // A binary_sensor row without a declared profile or device class is the
  // historical F6-02 rocker decoder (binary_sensor.py). Only an explicit null
  // from the backend proves "no device class"; an older snapshot omits it.
  if (platform === "binary_sensor" && !declared && deviceClass === null) return "rocker";
  return "radio";
}

const ACTUATOR_PLATFORMS = ["switch", "light", "cover"];
// Legacy sensor rows without a declared profile whose device class is known
// to report on a timer.
const SELF_REPORTING_CLASSES = ["temperature", "humidity", "powersensor"];

// The Devices tab groups cards by what they are. Wall rockers are reported
// by binary_sensor rows, so grouping by platform alone filed every rocker
// under sensors while the switch group held only relays.
function deviceGroup(device) {
  if (!device.configured) return "unconfigured";
  const platform = primaryPlatform(device.platforms);
  if (platform === "binary_sensor" && deviceIcon(device.platforms, device.eep, device.device_class) === "rocker") {
    return "rocker";
  }
  return platform === "sensor" ? "binary_sensor" : platform;
}

// Every configured row of a module, as listed by the backend (2.18.0).
function deviceChannels(device) {
  return Array.isArray(device.channels)
    ? device.channels.filter((channel) => channel && typeof channel === "object")
    : [];
}

// Relay outputs are stored zero-based and shown one-based.
function channelLabel(channel, t = EN) {
  if (!channel || !ACTUATOR_PLATFORMS.includes(channel.platform)) return null;
  const value = channel.channel;
  return Number.isInteger(value) && value >= 0 ? t("channel.label", { n: value + 1 }) : null;
}

// A channel's state uses the module's availability and radio freshness.
function channelStateDisplay(device, channel, now = Date.now(), t = EN) {
  return stateDisplay({
    available: device.available,
    state: channel.state,
    unit: channel.unit,
    last_seen: device.last_seen,
  }, now, t);
}

function isActuator(device) {
  return (Array.isArray(device.platforms) ? device.platforms : [])
    .some((platform) => ACTUATOR_PLATFORMS.includes(platform));
}

// True only for devices that transmit on a timer whether or not anything
// happens: 4BS sensors, 1BS contacts, heating valves. A wall switch, a remote,
// a window handle, a relay or a plug transmits only when it is used, so its
// silence says nothing about its health and must never raise an alarm.
function reportsByItself(device) {
  if (isActuator(device)) return false;
  const eep = typeof device.eep === "string" ? device.eep.toUpperCase() : "";
  if (eep) return eep.startsWith("A5-") || eep.startsWith("D5-");
  const platform = primaryPlatform(device.platforms);
  if (platform === "climate") return true;
  return platform === "sensor" && SELF_REPORTING_CLASSES.includes(device.device_class);
}

// One verdict per configured device, used for the card accent, the note
// under it and the "to check" count. context.gatewayHealthy is false when
// the dongle itself is down; context.listeningSince is when the integration
// started hearing, so "never heard" can be told from "not heard yet".
function deviceHealth(device, now = Date.now(), context = {}) {
  if (context.gatewayHealthy === false || device.available === false) {
    return { level: "critical", reason: "gateway_down", duration: null };
  }
  const heardAt = parsedTime(device.last_seen);
  const weak = heardAt !== null && signalLevel(device.last_rssi_dbm) === 1;
  if (!reportsByItself(device)) {
    if (weak) return { level: "warning", reason: "weak_signal", duration: null };
    if (heardAt === null) {
      return { level: "info", reason: isActuator(device) ? "never_actuator" : "never_event", duration: null };
    }
    return { level: "ok", reason: null, duration: null };
  }
  const since = heardAt !== null ? heardAt : parsedTime(context.listeningSince);
  const silence = since === null ? null : Math.max(0, now - since);
  if (silence !== null && silence >= SILENCE_CRITICAL_MS) {
    return { level: "critical", reason: "silent_critical", duration: silence };
  }
  if (silence !== null && silence >= SILENCE_WARNING_MS) {
    return { level: "warning", reason: "silent_warning", duration: silence };
  }
  if (weak) return { level: "warning", reason: "weak_signal", duration: null };
  if (heardAt === null) return { level: "info", reason: "never_periodic", duration: null };
  return { level: "ok", reason: null, duration: null };
}

function needsAttention(device, now = Date.now(), context = {}) {
  const level = deviceHealth(device, now, context).level;
  return level === "warning" || level === "critical";
}

function healthNote(health, t = EN) {
  if (!health || !health.reason) return null;
  return t(`health.${health.reason}`, {
    duration: health.duration === null ? "" : compactDuration(health.duration, t),
  });
}

// The passive inbox lives in memory and starts empty whenever the
// integration loads, and many actuators transmit only when an output
// changes: "Never seen" is then expected, not a radio fault.
function silenceNote(device, t = EN) {
  if (!device.configured || parsedTime(device.last_seen) !== null) return null;
  return t(isActuator(device) ? "silence.actuator" : "silence.other");
}

function filterEntries(entries, query, filter, now = Date.now(), context = {}) {
  const needle = String(query || "").trim().toLocaleLowerCase();
  return entries.filter((entry) => {
    if (filter === "unconfigured" && entry.configured) return false;
    if (filter === "attention" && !needsAttention(entry, now, context)) return false;
    if (filter === "active" && !freshness(entry.last_seen, now).active) return false;
    if (filter === "silent" && !freshness(entry.last_seen, now).silent) return false;
    if (!needle) return true;
    const channels = deviceChannels(entry);
    const haystack = [
      entry.name,
      entry.sender,
      entry.eep,
      entry.state,
      ...(entry.platforms || []),
      ...(entry.rorgs || []),
      ...channels.flatMap((channel) => [channel.name, channel.entity_id, channel.state]),
    ].filter((value) => value !== null && value !== undefined).join(" ").toLocaleLowerCase();
    return haystack.includes(needle);
  });
}

// Problems first, then by name: a device is found by reading down a list.
function sortDevices(devices, now = Date.now(), context = {}, locale) {
  const rank = { critical: 0, warning: 1, info: 2, ok: 2 };
  return [...devices].sort((left, right) => {
    const difference = rank[deviceHealth(left, now, context).level] - rank[deviceHealth(right, now, context).level];
    return difference || String(left.name || "").localeCompare(String(right.name || ""), locale, { numeric: true, sensitivity: "base" });
  });
}

function stateLabel(device, t = EN) {
  if (!device.available) return t("state.unavailable");
  if (!device.state) return t("state.unknown");
  const raw = String(device.state);
  const known = t(`state.${raw}`);
  if (known !== `state.${raw}`) return known;
  const label = raw.replaceAll("_", " ");
  return label.charAt(0).toUpperCase() + label.slice(1);
}

function stateTone(device) {
  if (!device.available || device.state === "unavailable") return "critical";
  if (!device.state || device.state === "unknown") return "unknown";
  if (["on", "open", "heat", "pressed", "alarm"].includes(device.state)) return "good";
  return "neutral";
}

function stateDisplay(device, now = Date.now(), t = EN) {
  const label = stateLabel(device, t);
  const hasState = Boolean(device.available && device.state && !["unknown", "unavailable"].includes(device.state));
  const unit = hasState && typeof device.unit === "string" && device.unit ? ` ${device.unit}` : "";
  const age = ageMilliseconds(device.last_seen, now);
  const stale = Boolean(hasState && age !== null && age >= SILENCE_CRITICAL_MS);
  return {
    text: `${label}${unit}${stale ? ` · ${t("state.last_known")}` : ""}`,
    tone: stale ? "neutral" : stateTone(device),
    stale,
  };
}

function shortTime(value) {
  const parsed = parsedTime(value);
  if (parsed === null) return "--:--:--";
  return new Date(parsed).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

function telegramData(record, t = EN) {
  if (!Array.isArray(record.data)) return t("telegram.redacted");
  if (!record.data.length) return t("telegram.empty");
  return record.data
    .map((value) => Number(value).toString(16).padStart(2, "0").toUpperCase())
    .join(" ");
}

function recordActivitySample(samples, count, at) {
  const current = Array.isArray(samples) ? samples : [];
  if (typeof count !== "number" || !Number.isFinite(count) || count < 0 || !Number.isFinite(at)) {
    return [...current];
  }
  return [...current, { count, at }]
    .sort((left, right) => left.at - right.at)
    .slice(-ACTIVITY_SAMPLE_LIMIT);
}

function activityBuckets(samples, now = Date.now(), minutes = ACTIVITY_MINUTES) {
  const valid = (Array.isArray(samples) ? samples : [])
    .filter((sample) => sample && Number.isFinite(sample.at) && Number.isFinite(sample.count) && sample.count >= 0)
    .sort((left, right) => left.at - right.at);
  const values = Array(minutes).fill(0);
  const start = now - minutes * 60000;
  for (let index = 1; index < valid.length; index += 1) {
    const previous = valid[index - 1];
    const current = valid[index];
    const elapsed = current.at - previous.at;
    const delta = current.count - previous.count;
    if (elapsed <= 0 || delta < 0 || current.at <= start || previous.at >= now) continue;
    const intervalStart = Math.max(previous.at, start);
    const intervalEnd = Math.min(current.at, now);
    for (let bucket = 0; bucket < minutes; bucket += 1) {
      const bucketStart = start + bucket * 60000;
      const bucketEnd = bucketStart + 60000;
      const overlap = Math.max(0, Math.min(intervalEnd, bucketEnd) - Math.max(intervalStart, bucketStart));
      if (overlap > 0) values[bucket] += delta * overlap / elapsed;
    }
  }
  return {
    ready: valid.length >= 3,
    values: values.map((value) => Math.round(value * 10) / 10),
  };
}

// --- Add tab -------------------------------------------------------------
// The Add tab shows what was heard since it was opened. Nothing is asked of
// the radio: the panel compares the passive inbox with what it held when the
// tab opened. A transmitter is followed by its reference, so this works
// while sender IDs are masked.

function nearbyKey(row) {
  return row && adoptableReference(row.ref);
}

// Remember how many messages each transmitter had sent when the tab opened.
function addBaseline(nearby) {
  const counts = {};
  for (const row of Array.isArray(nearby) ? nearby : []) {
    const key = nearbyKey(row);
    if (key) counts[key] = Number.isFinite(row.packet_count) ? row.packet_count : 0;
  }
  return counts;
}

// Split the inbox into what was heard since the baseline (in the order it
// first showed up, so a card never moves under a finger) and what was only
// heard earlier. `order` is the list of references already shown.
function addTabRows(nearby, baseline, order) {
  const rows = Array.isArray(nearby) ? nearby : [];
  const known = baseline && typeof baseline === "object" ? baseline : {};
  const sequence = Array.isArray(order) ? [...order] : [];
  const heard = new Map();
  const earlier = [];
  const arrivals = [];
  const strength = (row) => (typeof row.last_rssi_dbm === "number" ? row.last_rssi_dbm : -Infinity);
  for (const row of rows) {
    const key = nearbyKey(row);
    const total = Number.isFinite(row.packet_count) ? row.packet_count : 0;
    const before = key && Object.prototype.hasOwnProperty.call(known, key) ? known[key] : 0;
    // A transmitter evicted from the inbox and heard again restarts at one.
    const since = key ? (total >= before ? total - before : total) : 0;
    if (key && since > 0) {
      heard.set(key, { ...row, heard: since });
      if (!sequence.includes(key)) arrivals.push(row);
    } else if (!row.configured) {
      earlier.push(row);
    }
  }
  // Cards already shown keep their place. Those that turn up in the same
  // read go below them, what can be added first and the nearest first.
  arrivals.sort((left, right) => (
    Number(Boolean(left.configured)) - Number(Boolean(right.configured)) || strength(right) - strength(left)
  ));
  for (const row of arrivals) sequence.push(nearbyKey(row));
  const live = sequence.filter((key) => heard.has(key)).map((key) => heard.get(key));
  earlier.sort((left, right) => strength(right) - strength(left));
  return { live, earlier, order: sequence.filter((key) => heard.has(key)) };
}

// What a periodic read must change for the panel to be drawn again. Drawing
// replaces every element, so an unchanged snapshot is left alone and a tap in
// progress is never lost to a redraw.
function snapshotSignature(snapshot) {
  if (!snapshot) return "";
  const gateway = snapshot.gateway || {};
  const rows = (list, fields) => (Array.isArray(list) ? list : [])
    .map((row) => fields.map((field) => JSON.stringify(row[field])).join("~"))
    .join("|");
  return [
    gateway.available, gateway.worker_alive, gateway.received_radio_packets,
    gateway.last_packet_at, gateway.last_error, gateway.base_id,
    JSON.stringify(gateway.repeater || null),
    snapshot.simulation_allowed, JSON.stringify(snapshot.stream || null),
    rows(snapshot.devices, ["name", "sender", "state", "unit", "available", "last_seen", "packet_count", "last_rssi_dbm", "last_repeater_count", "channels"]),
    rows(snapshot.nearby, ["ref", "sender", "configured", "name", "last_seen", "packet_count", "last_rssi_dbm", "last_repeater_count", "rorgs"]),
  ].join("#");
}

function updateRelativeElement(element, t = EN, locale) {
  const value = element.dataset.relativeTime || null;
  const kind = element.dataset.relativeKind;
  if (kind === "seen" || kind === "used") {
    const status = freshness(value, Date.now(), t);
    // A device that only transmits when used is not "silent": it was last
    // used some time ago, which is said without a warning colour.
    const quiet = kind === "used";
    const tone = quiet || value === null ? "fresh" : status.tone;
    const age = ageMilliseconds(value);
    element.textContent = quiet && age !== null && age >= 60000
      ? t("fresh.used", { ago: relativeTime(value, Date.now(), t).toLocaleLowerCase(locale) })
      : status.text;
    element.classList.remove("tone-fresh", "tone-warning", "tone-critical");
    element.classList.add(`tone-${tone}`);
    element.title = value ? time(value, t, locale) : t("fresh.none.title");
  } else if (kind === "ago") {
    element.textContent = relativeTime(value, Date.now(), t);
    element.title = value ? time(value, t, locale) : t("fresh.none.title");
  } else {
    element.textContent = value ? t("packet.last", { ago: relativeTime(value, Date.now(), t).toLocaleLowerCase(locale) }) : t("packet.none");
    element.title = value ? time(value, t, locale) : t("packet.none.title");
  }
}

// Only a tag the browser accepts is used for dates, numbers and sorting.
function safeLocale(raw) {
  if (typeof raw !== "string" || !raw) return undefined;
  try {
    return Intl.DateTimeFormat.supportedLocalesOf([raw.replace("_", "-")])[0];
  } catch (_error) {
    return undefined;
  }
}

class EnOceanCustomPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = "devices";
    this._snapshot = null;
    this._signature = "";
    this._telegrams = [];
    this._telegramKeys = new Set();
    this._anonymize = true;
    this._streamActive = false;
    this._streamStarting = false;
    this._streamUnsubscribe = null;
    this._loading = false;
    this._reading = false;
    this._error = "";
    this._notice = "";
    this._adopting = false;
    this._query = "";
    this._filter = "all";
    this._activitySamples = [];
    this._connected = false;
    this._narrow = false;
    this._language = "en";
    this._locale = undefined;
    this._t = EN;
    this._pressedAt = 0;
    this._renderTimer = null;
    this._refreshInterval = 0;
    this._fastUntil = 0;
    this._readWhenReady = false;
    // Add tab: what the inbox held when the tab was opened (null until the
    // first read made after opening), and the cards already shown, in order.
    this._addBaseline = null;
    this._addOrder = [];
    this._addPacketsAtOpen = null;
    this._addShown = {};
    this._addAnnounced = 0;
    this._olderOpen = false;
  }

  set hass(hass) {
    this._hass = hass;
    if (this._readWhenReady && this._connected && hass) {
      // Connected before Home Assistant handed over its object: read now.
      this._readWhenReady = false;
      this._refresh();
    }
    const language = panelLanguage(hass);
    if (language === this._language) return;
    this._language = language;
    this._locale = safeLocale(hass && ((hass.locale && hass.locale.language) || hass.language));
    this._t = translator(language);
    if (this._connected) this._render();
  }

  get hass() {
    return this._hass;
  }

  // Home Assistant sets this on a phone, where the sidebar is hidden and the
  // panel has to offer the button that opens it.
  set narrow(value) {
    const narrow = Boolean(value);
    if (narrow === this._narrow) return;
    this._narrow = narrow;
    if (this._connected) this._render();
  }

  connectedCallback() {
    this._connected = true;
    this._rootListener = (event) => this._onClick(event);
    this._rootInputListener = (event) => this._onInput(event);
    this._rootKeydownListener = (event) => this._onKeydown(event);
    this._pressListener = () => {
      this._pressedAt = Date.now();
      this._keepAddTabLively();
    };
    this._releaseListener = () => { this._pressedAt = 0; };
    this._visibilityListener = () => {
      if (document.hidden) return;
      this._keepAddTabLively();
      this._refresh({ silent: true });
    };
    this.shadowRoot.addEventListener("click", this._rootListener);
    this.shadowRoot.addEventListener("input", this._rootInputListener);
    this.shadowRoot.addEventListener("keydown", this._rootKeydownListener);
    this.shadowRoot.addEventListener("pointerdown", this._pressListener);
    window.addEventListener("pointerup", this._releaseListener);
    window.addEventListener("pointercancel", this._releaseListener);
    document.addEventListener("visibilitychange", this._visibilityListener);
    if (this._hass) this._refresh();
    else this._readWhenReady = true;
    this._syncPolling();
    this._clockTimer = window.setInterval(() => this._updateRelativeTimes(), CLOCK_TICK_MS);
  }

  disconnectedCallback() {
    this._connected = false;
    window.clearInterval(this._refreshTimer);
    window.clearInterval(this._clockTimer);
    window.clearTimeout(this._renderTimer);
    this._renderTimer = null;
    this._refreshInterval = 0;
    this.shadowRoot.removeEventListener("click", this._rootListener);
    this.shadowRoot.removeEventListener("input", this._rootInputListener);
    this.shadowRoot.removeEventListener("keydown", this._rootKeydownListener);
    this.shadowRoot.removeEventListener("pointerdown", this._pressListener);
    window.removeEventListener("pointerup", this._releaseListener);
    window.removeEventListener("pointercancel", this._releaseListener);
    document.removeEventListener("visibilitychange", this._visibilityListener);
    this._stopStream();
    this._telegrams = [];
    this._telegramKeys.clear();
    this._activitySamples = [];
  }

  // Reads only. The Add tab reads more often so a device that was just used
  // shows up at once; nothing is read while the browser tab is hidden.
  _syncPolling() {
    if (!this._connected) return;
    const lively = this._tab === "nearby" && Date.now() < this._fastUntil;
    const interval = lively ? ADD_REFRESH_MS : REFRESH_MS;
    if (interval === this._refreshInterval) return;
    window.clearInterval(this._refreshTimer);
    this._refreshInterval = interval;
    this._refreshTimer = window.setInterval(() => {
      this._syncPolling();
      if (!document.hidden) this._refresh({ silent: true });
    }, interval);
  }

  // Opening the Add tab, touching it or coming back to it keeps it reading
  // every two seconds for a while longer.
  _keepAddTabLively() {
    if (this._tab !== "nearby") return;
    this._fastUntil = Date.now() + ADD_FAST_WINDOW_MS;
    this._syncPolling();
  }

  // A silent read is the periodic one: it shows no progress and draws again
  // only when what it read differs from what is on screen.
  async _refresh(options = {}) {
    const silent = options.silent === true;
    if (!this._hass || this._reading) return;
    this._reading = true;
    let draw = !silent;
    if (!silent) {
      this._loading = true;
      this._render();
    }
    try {
      const snapshot = await this._hass.callWS({
        type: "enocean_custom/panel",
        anonymize: this._anonymize,
      });
      const signature = snapshotSignature(snapshot);
      if (signature !== this._signature || this._error) draw = true;
      this._snapshot = snapshot;
      this._signature = signature;
      const now = Date.now();
      const last = this._activitySamples[this._activitySamples.length - 1];
      if (!last || now - last.at >= ACTIVITY_SAMPLE_MIN_MS) {
        this._activitySamples = recordActivitySample(
          this._activitySamples,
          snapshot.gateway.received_radio_packets,
          now
        );
      }
      this._error = "";
      if (this._trackAddTab()) draw = true;
    } catch (error) {
      const message = refusalMessage(error, this._t("error.snapshot"), this._t);
      if (message !== this._error) draw = true;
      this._error = message;
    } finally {
      this._reading = false;
      this._loading = false;
      if (draw) this._render();
    }
  }

  _resetAddTab() {
    this._addBaseline = null;
    this._addOrder = [];
    this._addPacketsAtOpen = null;
    this._addShown = {};
    this._addAnnounced = 0;
  }

  // The first snapshot read after the Add tab was opened is what "before"
  // means: only what is heard after it is listed as heard just now.
  _trackAddTab() {
    if (this._tab !== "nearby" || !this._snapshot || this._addBaseline !== null) return false;
    this._addBaseline = addBaseline(this._snapshot.nearby);
    this._addPacketsAtOpen = this._snapshot.gateway.received_radio_packets;
    return true;
  }

  // Choosing a tab never sends radio and calls no service: it only changes
  // what is drawn and how often the snapshot is read.
  _selectTab(tab) {
    if (!TABS.includes(tab)) return;
    const opened = tab !== this._tab;
    this._tab = tab;
    if (opened && tab === "nearby") this._resetAddTab();
    this._keepAddTabLively();
    this._syncPolling();
    this._render();
    if (opened && tab === "nearby") this._refresh({ silent: true });
  }

  async _startStream() {
    if (this._streamActive || this._streamStarting || !this._hass) return;
    this._streamStarting = true;
    this._render();
    try {
      this._streamUnsubscribe = await this._hass.connection.subscribeMessage(
        (event) => {
          this._telegrams.push(event);
          if (this._telegrams.length > MAX_TELEGRAMS) {
            this._telegrams.splice(0, this._telegrams.length - MAX_TELEGRAMS);
          }
          this._render();
        },
        {
          type: "enocean_custom/telegram_stream/subscribe",
          anonymize: this._anonymize,
        },
        { resubscribe: true }
      );
      this._streamActive = true;
      this._error = "";
    } catch (error) {
      this._error = refusalMessage(error, this._t("error.stream"), this._t);
      this._streamActive = false;
    } finally {
      this._streamStarting = false;
      this._render();
    }
  }

  _stopStream() {
    this._streamActive = false;
    this._streamStarting = false;
    if (this._streamUnsubscribe) {
      const unsubscribe = this._streamUnsubscribe;
      this._streamUnsubscribe = null;
      Promise.resolve(unsubscribe()).catch(() => {});
    }
  }

  // Navigation only. Radio learning is started from the integration page
  // (Configure → Add a device), where Home Assistant shows its progress and
  // lets the user cancel it. This panel never opens a learn window.
  _openCommissioning() {
    window.history.pushState(null, "", INTEGRATION_PAGE);
    window.dispatchEvent(new Event("location-changed"));
  }

  // Ask the backend to pre-fill the manual add form with one observed
  // transmitter, then open the integration page. Radio-silent. The
  // transmitter is named by its reference, which works while IDs are masked,
  // or by its revealed ID; a masked or malformed value is never sent.
  async _adopt(sender, reference) {
    const ref = adoptableReference(reference);
    const target = ref ? null : adoptableSender(sender);
    if (!ref && !target) {
      this._error = "";
      this._notice = this._t("notice.masked");
      this._render();
      return;
    }
    if (this._adopting || !this._hass) return;
    this._adopting = true;
    try {
      await this._hass.callWS(ref ? { type: ADOPT_COMMAND, ref } : { type: ADOPT_COMMAND, sender: target });
      this._error = "";
      this._notice = "";
      this._openCommissioning();
    } catch (error) {
      this._notice = "";
      this._error = refusalMessage(error, this._t("error.adopt"), this._t);
      this._render();
    } finally {
      this._adopting = false;
    }
  }

  _onInput(event) {
    if (!event.target.matches("[data-search]")) return;
    this._query = event.target.value;
    this._render();
  }

  _onKeydown(event) {
    const tab = event.target.closest("[role='tab']");
    if (!tab || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const current = TABS.indexOf(tab.dataset.tab);
    const next = event.key === "Home"
      ? 0
      : event.key === "End"
        ? TABS.length - 1
        : (current + (event.key === "ArrowRight" ? 1 : -1) + TABS.length) % TABS.length;
    this._selectTab(TABS[next]);
    this.shadowRoot.querySelector(`[data-tab='${this._tab}'][role='tab']`)?.focus();
  }

  async _onClick(event) {
    const button = event.target.closest("button");
    if (!button) return;
    const action = button.dataset.action;
    if (button.dataset.tab) {
      this._selectTab(button.dataset.tab);
      // A shortcut to a tab is not drawn on that tab: hand the focus on.
      if (button.dataset.shortcut) this.shadowRoot?.querySelector?.(`[data-tab='${this._tab}'][role='tab']`)?.focus();
    } else if (button.dataset.filter) {
      this._filter = button.dataset.filter;
      this._render();
    } else if (action === "refresh") {
      this._refresh();
    } else if (action === "privacy") {
      this._anonymize = !this._anonymize;
      this._notice = "";
      if (this._streamActive) {
        this._stopStream();
        this._telegrams = [];
        this._telegramKeys.clear();
        await this._startStream();
      }
      await this._refresh();
    } else if (action === "stream") {
      if (this._streamActive) this._stopStream();
      else await this._startStream();
      this._render();
    } else if (action === "clear") {
      this._telegrams = [];
      this._telegramKeys.clear();
      this._render();
    } else if (action === "commissioning") {
      this._openCommissioning();
    } else if (action === "adopt") {
      await this._adopt(button.dataset.sender, button.dataset.ref);
    } else if (action === "attention") {
      this._filter = "attention";
      this._query = "";
      this._selectTab("devices");
      this.shadowRoot?.querySelector?.("[data-filter='attention']")?.focus();
    } else if (action === "see-nearby") {
      this._olderOpen = true;
      this._selectTab("nearby");
      this.shadowRoot?.querySelector?.("[data-tab='nearby'][role='tab']")?.focus();
    } else if (action === "add-restart") {
      this._resetAddTab();
      this._render();
      this._refresh({ silent: true });
    } else if (action === "menu") {
      this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true }));
    } else if (action === "more-info") {
      this.dispatchEvent(new CustomEvent("hass-more-info", {
        bubbles: true,
        composed: true,
        detail: { entityId: button.dataset.entityId },
      }));
    }
  }

  _control(label, action, className = "", focusKey = action) {
    const control = node("button", label, className);
    control.type = "button";
    control.dataset.action = action;
    control.dataset.focusKey = focusKey;
    return control;
  }

  // The reference is always attached; the ID only when it is revealed.
  _adoptTarget(control, row) {
    const reference = adoptableReference(row.ref);
    const sender = adoptableSender(row.sender);
    if (reference) control.dataset.ref = reference;
    if (sender) control.dataset.sender = sender;
    control.title = this._t(reference || sender ? "add.card.add.title" : "notice.masked");
  }

  _relative(value, kind, className) {
    const element = node("span", undefined, className);
    element.dataset.relativeTime = value || "";
    element.dataset.relativeKind = kind;
    updateRelativeElement(element, this._t, this._locale);
    return element;
  }

  _updateRelativeTimes() {
    this.shadowRoot.querySelectorAll("[data-relative-time]")
      .forEach((element) => updateRelativeElement(element, this._t, this._locale));
  }

  _identifier(value, className = "sender") {
    if (!value || value === MASKED) return null;
    return node("code", value, className);
  }

  _number(value) {
    return typeof value === "number" && Number.isFinite(value) ? value.toLocaleString(this._locale) : "0";
  }

  _signal(value, withLabel = false) {
    const t = this._t;
    const level = signalLevel(value);
    const tone = signalTone(value);
    const gauge = node("span", undefined, `signal tone-${tone}`);
    const description = level
      ? t("signal.aria", { label: signalLabel(value, t), value: rssi(value) })
      : t("signal.none");
    gauge.title = description;
    gauge.setAttribute("role", "img");
    gauge.setAttribute("aria-label", description);
    const bars = node("span", undefined, "signal-bars");
    bars.setAttribute("aria-hidden", "true");
    for (let index = 1; index <= 4; index += 1) {
      bars.append(node("span", undefined, `signal-bar bar-${index}${index <= level ? " active" : ""}`));
    }
    gauge.append(bars);
    if (withLabel && level) gauge.append(node("span", signalLabel(value, t), "signal-word"));
    const label = node("span", rssi(value), "signal-value");
    if (level) label.dataset.value = String(value);
    gauge.append(label);
    return gauge;
  }

  _badge(text, tone = "neutral", className = "") {
    return node("span", text, `badge tone-${tone}${className ? ` ${className}` : ""}`);
  }

  // One line per configured row of a module: its name, its one-based output,
  // its own entity and the state of that entity. Radio facts stay on the card.
  _channelList(device, channels) {
    const t = this._t;
    const list = node("ul", undefined, "channel-list");
    list.setAttribute("aria-label", t("channel.list", { name: device.name }));
    for (const [index, channel] of channels.entries()) {
      const item = node("li", undefined, "channel-row");
      const text = node("div", undefined, "channel-text");
      const label = channelLabel(channel, t);
      const name = node("span", channel.name, "channel-name");
      if (label) text.append(node("span", label, "channel-label"));
      text.append(name);
      if (channel.entity_id) {
        // An entity ID wraps after a dot or an underscore rather than in the
        // middle of a word.
        const entity = node("code", undefined, "channel-entity");
        for (const piece of String(channel.entity_id).split(/([._])/)) {
          if (!piece) continue;
          entity.append(piece);
          if (piece === "." || piece === "_") entity.append(document.createElement("wbr"));
        }
        text.append(entity);
      }
      const state = channelStateDisplay(device, channel, Date.now(), t);
      item.append(text, this._badge(state.text, state.tone, `state-value channel-state${state.stale ? " is-stale" : ""}`));
      if (channel.entity_id) {
        const more = this._control(t("details"), "more-info", "details-button", `more-info:${channel.entity_id}:${index}`);
        more.dataset.entityId = channel.entity_id;
        more.setAttribute("aria-label", t("details.aria", { name: channel.name }));
        item.append(more);
      }
      list.append(item);
    }
    return list;
  }

  _empty(title, description, action) {
    const empty = node("section", undefined, "empty-state");
    empty.append(icon("radio", "empty-icon"), node("h3", title), node("p", description));
    if (action) empty.append(action);
    return empty;
  }

  _healthContext() {
    const gateway = this._snapshot ? this._snapshot.gateway : {};
    return {
      gatewayHealthy: Boolean(gateway.available && gateway.worker_alive),
      listeningSince: gateway.listening_since || null,
    };
  }

  _styles() {
    const style = document.createElement("style");
    style.textContent = `
      :host {
        display: block;
        min-height: 100%;
        max-width: 100%;
        background: var(--primary-background-color, #fafafa);
        color: var(--primary-text-color, #1c1b1f);
        font-family: var(--paper-font-body1_-_font-family, Roboto, Arial, sans-serif);
      }
      * { box-sizing: border-box; }
      .wrap { width: 100%; max-width: 1280px; min-width: 0; margin: 0 auto; padding: 20px 24px 36px; }
      .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }
      .panel-header { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 14px; }
      .title-block { flex: 1 1 auto; min-width: 0; }
      h1 { margin: 0; font-size: 29px; line-height: 1.15; letter-spacing: -0.6px; font-weight: 700; }
      h2, h3, p { margin-top: 0; }
      h2 { font-size: 19px; line-height: 1.3; }
      h3 { font-size: 16px; line-height: 1.35; }
      .subtitle { margin: 5px 0 0; color: var(--secondary-text-color); font-size: 14px; }
      .muted { color: var(--secondary-text-color); }
      .small { font-size: 12px; }
      .header-actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex-wrap: wrap; min-width: 0; }
      button, input { font: inherit; }
      button {
        min-width: 44px;
        min-height: 44px;
        border: 1px solid var(--divider-color);
        border-radius: 11px;
        padding: 9px 13px;
        background: var(--card-background-color);
        color: var(--primary-text-color);
        cursor: pointer;
        font-weight: 550;
        transition: background-color 150ms ease, border-color 150ms ease, box-shadow 150ms ease, transform 150ms ease;
      }
      button:hover { border-color: var(--primary-color); box-shadow: 0 3px 10px rgba(0,0,0,.08); }
      button:active { transform: translateY(1px); }
      button:disabled { cursor: default; opacity: .55; box-shadow: none; transform: none; }
      button.primary { border-color: var(--primary-color); background: var(--primary-color); color: var(--text-primary-color); }
      button.primary-outline { border-color: var(--primary-color); background: transparent; color: var(--primary-color); box-shadow: inset 0 0 0 1px var(--primary-color); }
      button.with-icon { display: inline-flex; align-items: center; justify-content: center; gap: 6px; }
      button.with-icon .icon { width: 19px; height: 19px; }
      button:focus-visible, input:focus-visible, summary:focus-visible { outline: 3px solid var(--primary-color); outline-offset: 3px; }
      .icon { width: 24px; height: 24px; display: block; flex: 0 0 auto; }
      .icon-button { display: inline-grid; place-items: center; width: 44px; padding: 9px; }
      .icon-button .icon { width: 21px; height: 21px; }
      .menu-button { border-color: transparent; background: transparent; }
      .privacy-toggle { display: inline-flex; align-items: center; justify-content: center; gap: 7px; }
      .privacy-toggle .icon { width: 19px; height: 19px; }
      .privacy-state { padding-left: 7px; border-left: 1px solid currentColor; color: var(--secondary-text-color); font-size: 10px; font-weight: 500; text-transform: uppercase; }
      .tabs { display: inline-flex; max-width: 100%; gap: 4px; margin-bottom: 16px; padding: 4px; border: 1px solid var(--divider-color); border-radius: 14px; background: var(--secondary-background-color); }
      .tabs button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 100px; border: 0; background: transparent; box-shadow: none; color: var(--secondary-text-color); }
      .tabs button .icon { width: 19px; height: 19px; }
      .tabs button[aria-selected="true"] { background: var(--card-background-color); color: var(--primary-color); box-shadow: 0 2px 8px rgba(0,0,0,.12); }
      .tab-panel { min-width: 0; }
      .card { min-width: 0; background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 18px; box-shadow: 0 5px 18px rgba(0,0,0,.055); }
      .status-bar { display: flex; align-items: center; gap: 6px 14px; flex-wrap: wrap; padding: 9px 14px; margin-bottom: 12px; font-size: 13px; }
      .status-bar.offline { border-color: var(--error-color, #b3261e); }
      .status-main { display: inline-flex; align-items: center; gap: 8px; font-weight: 650; color: var(--error-color, #b3261e); }
      .status-main.healthy { color: var(--success-color, #137333); }
      .status-bar .last-packet { color: var(--secondary-text-color); font-size: 13px; text-align: left; }
      .status-counts { display: inline-flex; align-items: center; gap: 8px; margin-left: auto; color: var(--secondary-text-color); }
      .status-fine { display: inline-flex; align-items: center; gap: 4px; color: var(--success-color, #137333); font-weight: 600; }
      .status-fine .icon { width: 16px; height: 16px; }
      button.status-attention { display: inline-flex; align-items: center; gap: 5px; min-height: 36px; padding: 5px 11px; border-color: var(--warning-color, #8a4300); color: var(--warning-color, #8a4300); font-size: 13px; }
      button.status-attention .icon { width: 16px; height: 16px; }
      .status-help { flex-basis: 100%; margin: 2px 0 0; color: var(--primary-text-color); }
      .health-card { padding: 18px 20px; margin-bottom: 16px; background: linear-gradient(135deg, var(--card-background-color), var(--secondary-background-color)); }
      .health-top { display: flex; align-items: center; gap: 12px; min-width: 0; }
      .gateway-mark { display: grid; place-items: center; width: 46px; height: 46px; flex: 0 0 auto; border-radius: 14px; background: var(--card-background-color); color: var(--primary-color); box-shadow: 0 3px 12px rgba(0,0,0,.08); }
      .gateway-mark .icon { width: 27px; height: 27px; }
      .health-heading { flex: 1; min-width: 0; }
      .health-title-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
      .health-title-line h2 { margin: 0; }
      .health-heading p { margin: 4px 0 0; color: var(--secondary-text-color); font-size: 13px; }
      .status-dot { width: 12px; height: 12px; flex: 0 0 auto; border-radius: 50%; background: var(--error-color); box-shadow: 0 0 0 4px rgba(244,67,54,.12); }
      .status-dot.healthy { background: var(--success-color, #137333); animation: gateway-pulse 2.2s ease-out infinite; }
      .health-state { display: inline-flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 650; color: var(--error-color); }
      .health-state.healthy { color: var(--success-color, #137333); }
      .last-packet { flex: 0 0 auto; color: var(--secondary-text-color); font-size: 13px; text-align: right; }
      .health-metrics { display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 9px; margin-top: 14px; }
      .metric { position: relative; min-width: 0; padding: 10px 12px; border: 1px solid var(--divider-color); border-radius: 13px; background: var(--card-background-color); }
      .metric-header { display: flex; align-items: center; justify-content: space-between; height: 20px; color: var(--secondary-text-color); }
      .metric-header .icon { width: 18px; height: 18px; }
      .metric-value { display: block; min-width: 0; margin-top: 3px; font-size: 20px; line-height: 1.2; font-weight: 700; letter-spacing: -.3px; overflow-wrap: anywhere; }
      .metric-label { display: block; margin-top: 3px; color: var(--secondary-text-color); font-size: 11px; line-height: 1.3; font-weight: 600; }
      .metric-detail { display: block; margin-top: 2px; color: var(--secondary-text-color); font-size: 11px; }
      .metric.tone-good .metric-value, .metric.tone-good .metric-header { color: var(--success-color, #137333); }
      .metric.tone-warning .metric-value, .metric.tone-warning .metric-header { color: var(--warning-color, #8a4300); }
      .metric.tone-critical .metric-value, .metric.tone-critical .metric-header { color: var(--error-color, #b3261e); }
      .activity-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--disabled-color, #737d8c); }
      .activity-dot.active { background: var(--success-color, #137333); box-shadow: 0 0 0 3px rgba(19,115,51,.13); }
      .activity-chart-block { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--divider-color); }
      .activity-heading { display: flex; align-items: center; gap: 7px; margin-bottom: 5px; color: var(--secondary-text-color); font-size: 12px; }
      .activity-heading .icon { width: 16px; height: 16px; }
      .activity-status { margin-left: auto; font-size: 12px; }
      .activity-chart { display: block; width: 100%; height: 54px; overflow: visible; }
      .activity-bar { fill: var(--primary-color); opacity: .78; }
      .activity-bar.empty { fill: var(--panel-signal-empty, #737d8c); opacity: .32; }
      .activity-baseline { stroke: var(--divider-color); stroke-width: 1; }
      .error { margin: 0 0 16px; padding: 12px 14px; border: 1px solid var(--error-color); border-radius: 12px; color: var(--error-color); background: var(--card-background-color); }
      .notice { margin: 0 0 16px; padding: 12px 14px; border: 1px solid var(--primary-color); border-radius: 12px; background: var(--card-background-color); }
      .device-tools { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 11px; margin-bottom: 3px; }
      .search-box { position: relative; flex: 1 1 240px; min-width: 0; }
      .search-box .icon { position: absolute; left: 13px; top: 12px; width: 21px; height: 21px; color: var(--secondary-text-color); pointer-events: none; }
      .search-box input { width: 100%; min-height: 46px; padding: 10px 12px 10px 43px; border: 1px solid var(--divider-color); border-radius: 12px; background: var(--primary-background-color); color: var(--primary-text-color); }
      .search-box input::placeholder { color: var(--secondary-text-color); opacity: 1; }
      .filters { display: flex; max-width: 100%; gap: 6px; flex-wrap: nowrap; overflow-x: auto; overscroll-behavior-inline: contain; scrollbar-width: thin; }
      .filters button { flex: 0 0 auto; min-height: 44px; padding: 8px 12px; font-size: 13px; }
      .filters button[aria-pressed="true"] { border-color: var(--primary-color); color: var(--primary-color); box-shadow: inset 0 0 0 1px var(--primary-color); }
      .results-count { flex-basis: 100%; margin: -2px 2px 0; color: var(--secondary-text-color); font-size: 12px; }
      .platform-group { min-width: 0; margin-top: 16px; }
      .group-heading { display: flex; align-items: center; gap: 9px; margin: 0 2px 10px; }
      .group-heading h2 { margin: 0; font-size: 17px; }
      .group-count { display: inline-grid; place-items: center; min-width: 25px; height: 25px; padding: 0 7px; border-radius: 999px; background: var(--secondary-background-color); color: var(--primary-text-color); font-size: 12px; font-weight: 700; }
      .device-grid, .nearby-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 13px; min-width: 0; }
      .device-card, .nearby-card { display: flex; flex-direction: column; padding: 14px; transition: border-color 160ms ease, box-shadow 160ms ease, transform 160ms ease; }
      .device-card:hover, .nearby-card:hover { border-color: var(--primary-color); box-shadow: 0 8px 24px rgba(0,0,0,.09); transform: translateY(-1px); }
      .device-card.accent-warning { border-color: var(--warning-color, #8a4300); }
      .device-card.accent-critical { border-color: var(--error-color, #b3261e); box-shadow: inset 0 0 0 1px var(--error-color, #b3261e), 0 5px 18px rgba(0,0,0,.055); }
      .device-heading { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 8px 10px; min-width: 0; }
      .device-icon { display: grid; place-items: center; width: 40px; height: 40px; flex: 0 0 auto; border-radius: 12px; background: var(--secondary-background-color); color: var(--primary-color); }
      .device-title { flex: 1 1 130px; min-width: 0; }
      .device-title h3 { margin: 1px 0 3px; overflow-wrap: anywhere; }
      .sender { display: block; color: var(--secondary-text-color); font-family: var(--code-font-family, monospace); font-size: 12px; overflow-wrap: anywhere; }
      .badge { display: inline-flex; align-items: center; justify-content: center; min-height: 24px; max-width: 100%; padding: 3px 9px; border: 1px solid var(--divider-color); border-radius: 999px; background: var(--card-background-color); color: var(--primary-text-color); font-size: 11px; line-height: 1.25; font-weight: 650; white-space: normal; text-align: center; }
      .device-heading > .badge { flex: 0 1 auto; margin-top: 2px; }
      .badge.tone-good { border-color: var(--success-color, #137333); color: var(--success-color, #137333); }
      .badge.tone-fresh { color: var(--secondary-text-color); }
      .badge.tone-warning { border-color: var(--warning-color, #8a4300); color: var(--warning-color, #8a4300); }
      .badge.tone-critical { border-color: var(--error-color, #b3261e); color: var(--error-color, #b3261e); }
      .state-value.is-stale { border-color: var(--divider-color); background: var(--secondary-background-color); color: var(--secondary-text-color); font-weight: 550; }
      .device-tags { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 11px 0 10px; }
      .eep, .hop-badge, .rorg-badge { font-family: var(--code-font-family, monospace); font-size: 10px; }
      .count-badge { color: var(--secondary-text-color); font-weight: 550; }
      .freshness { border-width: 1px; gap: 6px; }
      .freshness::before { content: ""; width: 7px; height: 7px; flex: 0 0 auto; border-radius: 50%; background: currentColor; }
      .channel-list { list-style: none; margin: 0 0 10px; padding: 0; display: grid; gap: 6px; }
      .channel-row { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border: 1px solid var(--divider-color); border-radius: 8px; }
      .channel-text { display: flex; flex-direction: column; min-width: 0; flex: 1 1 auto; }
      .channel-label { color: var(--secondary-text-color); font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em; }
      .channel-name { font-weight: 550; overflow-wrap: anywhere; }
      .channel-entity { color: var(--secondary-text-color); font-size: 11px; overflow-wrap: anywhere; }
      .channel-row button.details-button { min-height: 36px; }
      .health-note { display: flex; align-items: flex-start; gap: 7px; margin: 0 0 10px; font-size: 12.5px; line-height: 1.4; color: var(--secondary-text-color); }
      .health-note .icon { width: 17px; height: 17px; margin-top: 1px; }
      .health-note.level-warning { color: var(--warning-color, #8a4300); }
      .health-note.level-critical { color: var(--error-color, #b3261e); }
      .device-footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; margin-top: auto; padding-top: 8px; border-top: 1px solid var(--divider-color); }
      button.details-button { flex: 0 0 auto; min-height: 44px; padding: 8px 4px; border-color: transparent; background: transparent; color: var(--primary-color); box-shadow: none; font-size: 12px; font-weight: 550; text-decoration: underline; text-underline-offset: 3px; }
      button.details-button:hover { border-color: transparent; background: var(--secondary-background-color); box-shadow: none; }
      .signal { display: inline-flex; align-items: flex-end; gap: 9px; min-width: 0; }
      .signal-bars { display: inline-flex; align-items: flex-end; gap: 3px; height: 22px; flex: 0 0 auto; color: var(--panel-signal-empty, #737d8c); }
      .signal-bar { display: block; width: 6px; border-radius: 2px 2px 1px 1px; background: currentColor; opacity: 1; }
      .signal-bar.bar-1 { height: 6px; } .signal-bar.bar-2 { height: 11px; }
      .signal-bar.bar-3 { height: 16px; } .signal-bar.bar-4 { height: 22px; }
      .signal.tone-good .signal-bar.active { color: var(--success-color, #137333); }
      .signal.tone-warning .signal-bar.active { color: var(--warning-color, #8a4300); }
      .signal.tone-critical .signal-bar.active { color: var(--error-color, #b3261e); }
      .signal-word { color: var(--primary-text-color); font-size: 13px; line-height: 1.4; font-weight: 650; white-space: nowrap; }
      .signal-value { color: var(--secondary-text-color); font-size: 14px; line-height: 1.4; font-weight: 650; white-space: nowrap; }
      .signal-word + .signal-value { font-size: 12px; font-weight: 500; }
      .signal.tone-good .signal-value { color: var(--success-color, #137333); }
      .signal.tone-warning .signal-value { color: var(--warning-color, #8a4300); }
      .signal.tone-critical .signal-value { color: var(--error-color, #b3261e); }
      .empty-state { display: grid; justify-items: center; padding: 38px 22px; text-align: center; }
      .empty-icon { width: 58px; height: 58px; margin-bottom: 14px; color: var(--secondary-text-color); opacity: .65; }
      .empty-state h3 { margin-bottom: 7px; }
      .empty-state p { max-width: 480px; margin: 0; color: var(--secondary-text-color); }
      .empty-state button { margin-top: 16px; }
      .more-nearby { display: flex; align-items: center; justify-content: space-between; gap: 10px 16px; flex-wrap: wrap; margin-top: 18px; padding: 12px 14px; color: var(--secondary-text-color); font-size: 13px; }
      .more-nearby p { flex: 1 1 240px; margin: 0; }
      .add-intro { padding: 16px 18px; margin-bottom: 14px; }
      .add-intro h2 { margin: 0 0 8px; }
      .add-steps { margin: 0; padding-left: 22px; display: grid; gap: 5px; font-size: 14px; line-height: 1.45; }
      .add-listening { display: flex; align-items: center; gap: 6px 10px; flex-wrap: wrap; margin-top: 12px; padding-top: 11px; border-top: 1px solid var(--divider-color); font-size: 13px; }
      .add-listening strong { color: var(--success-color, #137333); }
      .add-listening .add-since { flex: 1 1 180px; color: var(--secondary-text-color); }
      .group-heading .restart-button { margin-left: auto; min-height: 36px; padding: 5px 11px; font-size: 13px; }
      .listen-dot { width: 10px; height: 10px; flex: 0 0 auto; border-radius: 50%; background: var(--success-color, #137333); animation: gateway-pulse 2.2s ease-out infinite; }
      .add-section { margin-top: 4px; }
      .add-waiting { border: 1px dashed var(--divider-color); border-radius: 18px; padding: 26px 20px; }
      .add-waiting .empty-icon { width: 44px; height: 44px; margin-bottom: 10px; }
      .nearby-card h3 { margin: 0 0 3px; }
      .nearby-card.live { border-color: var(--primary-color); }
      .nearby-card.live.known { border-color: var(--divider-color); }
      .nearby-card.reacted { animation: card-reacted 1.1s ease-out; }
      .kind-hint { margin: 0; color: var(--secondary-text-color); font-size: 12.5px; line-height: 1.35; }
      .card-note { margin: 10px 0 0; font-size: 13px; line-height: 1.4; }
      .pairing-hint { margin: 10px 0 0; padding: 8px 10px; border-radius: 10px; background: var(--secondary-background-color); font-size: 12.5px; line-height: 1.4; }
      .heard-count { font-size: 12px; }
      .nearby-facts { display: flex; align-items: center; justify-content: space-between; gap: 8px 12px; flex-wrap: wrap; margin-top: 11px; padding-top: 10px; border-top: 1px solid var(--divider-color); color: var(--secondary-text-color); font-size: 12px; }
      .nearby-card .adopt-button { width: 100%; margin-top: 11px; }
      details.add-older { margin-top: 16px; padding: 0; }
      details.add-older > summary { display: flex; align-items: center; gap: 9px; min-height: 48px; padding: 10px 16px; cursor: pointer; font-weight: 600; border-radius: 18px; list-style: none; }
      details.add-older > summary::-webkit-details-marker { display: none; }
      details.add-older > summary::before { content: ""; width: 8px; height: 8px; flex: 0 0 auto; border-right: 2px solid currentColor; border-bottom: 2px solid currentColor; transform: rotate(-45deg); transition: transform 150ms ease; }
      details.add-older[open] > summary::before { transform: rotate(45deg); }
      .older-body { padding: 0 14px 14px; }
      .older-body > p { margin: 0 2px 12px; color: var(--secondary-text-color); font-size: 13px; }
      .add-other { margin-top: 16px; padding: 16px 18px; }
      .add-other h2 { margin: 0 0 10px; font-size: 17px; }
      .add-other-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px 20px; }
      .add-other-item h3 { margin: 0 0 3px; font-size: 14px; }
      .add-other-item p { margin: 0; color: var(--secondary-text-color); font-size: 13px; line-height: 1.45; }
      .add-other button { margin-top: 14px; }
      .telegram-shell { overflow: hidden; }
      .telegram-controls { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 18px; }
      .telegram-heading { min-width: 0; }
      .telegram-title { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
      .telegram-title h2 { margin: 0; }
      .telegram-heading p { margin: 5px 0 0; color: var(--secondary-text-color); font-size: 12px; }
      .stream-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--disabled-color, #737d8c); }
      .stream-dot.active { background: var(--success-color, #137333); box-shadow: 0 0 0 4px rgba(19,115,51,.13); }
      .telegram-actions { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; }
      .line-count { padding: 6px 9px; border-radius: 8px; background: var(--secondary-background-color); color: var(--primary-text-color); font-family: var(--code-font-family, monospace); font-size: 12px; white-space: nowrap; }
      .telegram-list { border-top: 1px solid var(--divider-color); background: var(--secondary-background-color); }
      .telegram-row { display: grid; grid-template-columns: 64px 50px minmax(0,1fr) 78px; align-items: center; gap: 11px; min-width: 0; height: 80px; padding: 10px 16px; border-bottom: 1px solid var(--divider-color); }
      .telegram-row:last-child { border-bottom: 0; }
      .telegram-row.is-new { animation: telegram-in 240ms ease-out; }
      .telegram-time { color: var(--secondary-text-color); font-family: var(--code-font-family, monospace); font-size: 12px; }
      .rorg-chip { display: inline-flex; align-items: center; justify-content: center; width: 50px; height: 24px; padding: 2px 6px; border-radius: 7px; font-family: var(--code-font-family, monospace); font-size: 11px; line-height: 16px; font-weight: 800; background: var(--card-background-color); }
      .rorg-rps { color: var(--panel-rorg-rps, #175cd3); border: 1px solid var(--panel-rorg-rps, #175cd3); }
      .rorg-1bs { color: var(--panel-rorg-1bs, #6d28d9); border: 1px solid var(--panel-rorg-1bs, #6d28d9); }
      .rorg-4bs { color: var(--panel-rorg-4bs, #00758a); border: 1px solid var(--panel-rorg-4bs, #00758a); }
      .rorg-vld { color: var(--panel-rorg-vld, #4b5565); border: 1px solid var(--panel-rorg-vld, #4b5565); }
      .rorg-other { color: var(--secondary-text-color); border: 1px solid var(--divider-color); }
      .telegram-main { min-width: 0; overflow: hidden; }
      .telegram-summary { display: flex; align-items: center; gap: 7px; flex-wrap: nowrap; min-width: 0; height: 24px; font-size: 13px; line-height: 20px; }
      .telegram-summary strong { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
      .simulated { flex: 0 0 auto; gap: 4px; height: 22px; min-height: 22px; padding: 2px 7px; border: 1px dashed var(--panel-simulated, #a60883); color: var(--panel-simulated, #a60883); background: var(--card-background-color); border-radius: 6px; font-size: 10px; line-height: 16px; font-weight: 850; letter-spacing: .35px; white-space: nowrap; }
      .simulated-icon { width: 13px; height: 13px; }
      .telegram-meta { height: 18px; margin-top: 4px; color: var(--secondary-text-color); font-family: var(--code-font-family, monospace); font-size: 12px; line-height: 18px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
      .telegram-rssi { justify-self: end; font-family: var(--code-font-family, monospace); font-size: 13px; font-weight: 700; white-space: nowrap; }
      .telegram-rssi.tone-good { color: var(--success-color, #137333); }
      .telegram-rssi.tone-warning { color: var(--warning-color, #8a4300); }
      .telegram-rssi.tone-critical { color: var(--error-color, #b3261e); }
      .telegram-rssi.tone-unknown { color: var(--secondary-text-color); }
      .telegram-empty { border-top: 1px solid var(--divider-color); }
      .gateway-grid { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 16px; }
      .gateway-card { padding: 20px; }
      .gateway-card h2 { margin-bottom: 15px; }
      .gateway-help { grid-column: 1 / -1; border-color: var(--error-color, #b3261e); }
      .gateway-help p { margin: 0; }
      .facts { display: grid; grid-template-columns: minmax(105px,.8fr) minmax(0,1.2fr); gap: 10px 16px; margin: 0; font-size: 13px; }
      dt { color: var(--secondary-text-color); }
      dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
      .gateway-note { margin: 18px 0 0; padding-top: 14px; border-top: 1px solid var(--divider-color); color: var(--secondary-text-color); font-size: 12px; }
      .ok { color: var(--success-color, #137333); } .bad { color: var(--error-color, #b3261e); }
      code { font-family: var(--code-font-family, monospace); }
      @keyframes gateway-pulse {
        0% { box-shadow: 0 0 0 0 rgba(19,115,51,.38); }
        65%, 100% { box-shadow: 0 0 0 9px rgba(19,115,51,0); }
      }
      @keyframes telegram-in {
        from { opacity: 0; transform: translateY(-5px); }
        to { opacity: 1; transform: translateY(0); }
      }
      @keyframes card-reacted {
        0% { box-shadow: 0 0 0 0 var(--primary-color); }
        30% { box-shadow: 0 0 0 4px var(--primary-color); }
        100% { box-shadow: 0 0 0 0 transparent; }
      }
      @media (min-width: 901px) {
        .wrap { padding-top: 16px; }
        .panel-header { margin-bottom: 10px; }
        .tabs { margin-bottom: 12px; }
        .health-card { display: grid; grid-template-columns: minmax(280px,.85fr) minmax(0,1.65fr); gap: 10px 18px; padding: 14px 16px; margin-bottom: 12px; }
        .health-top { grid-column: 1; grid-row: 1; }
        .health-metrics { grid-column: 2; grid-row: 1 / span 2; margin-top: 0; }
        .activity-chart-block { grid-column: 1; grid-row: 2; margin-top: 0; padding-top: 7px; }
        .metric { padding: 9px 10px; }
        .metric-value { font-size: 19px; }
        .device-tools { flex-wrap: nowrap; padding: 10px; margin-bottom: 0; }
        .results-count { flex: 0 0 auto; margin: 0 2px; white-space: nowrap; }
        .platform-group { margin-top: 12px; }
        .device-card, .nearby-card { padding: 12px; }
        .device-tags { margin: 8px 0; }
        .device-footer { padding-top: 6px; }
      }
      @media (max-width: 800px) {
        .health-top { flex-wrap: wrap; }
        .gateway-grid { grid-template-columns: minmax(0,1fr); }
        .health-card .last-packet { flex-basis: 100%; text-align: left; padding-left: 58px; margin-top: -8px; }
      }
      @media (max-width: 600px) {
        .wrap { padding: 10px 10px calc(74px + env(safe-area-inset-bottom, 0px)); }
        .panel-header { gap: 6px; margin-bottom: 8px; flex-wrap: nowrap; }
        h1 { font-size: 21px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .subtitle { display: none; }
        .header-actions { flex-wrap: nowrap; gap: 6px; }
        .header-actions button { min-width: 0; padding-inline: 10px; font-size: 13px; white-space: nowrap; }
        .header-actions .icon-button, .header-actions .privacy-toggle { min-width: 44px; width: 44px; padding: 9px; }
        /* On a phone the tab bar at the bottom already offers Add. */
        .header-actions .add-shortcut { display: none; }
        .privacy-toggle .privacy-label, .privacy-toggle .privacy-state { display: none; }
        .privacy-toggle .icon { width: 21px; height: 21px; }
        .tabs { position: fixed; z-index: 20; left: 0; right: 0; bottom: 0; display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); width: 100%; max-width: none; gap: 2px; margin: 0; padding: 5px 6px calc(5px + env(safe-area-inset-bottom, 0px)); border: 0; border-top: 1px solid var(--divider-color); border-radius: 0; background: var(--card-background-color); box-shadow: 0 -5px 18px rgba(0,0,0,.1); }
        .tabs button { flex-direction: column; gap: 2px; min-width: 0; min-height: 50px; padding: 4px 2px; font-size: 11px; line-height: 14px; }
        .tabs button .icon { width: 19px; height: 19px; }
        .status-bar { padding: 8px 10px; margin-bottom: 8px; border-radius: 13px; gap: 4px 10px; font-size: 12.5px; }
        .status-bar .last-packet { font-size: 12.5px; }
        .status-counts { margin-left: 0; flex-basis: 100%; justify-content: space-between; }
        .health-card { padding: 8px; margin-bottom: 8px; border-radius: 15px; }
        .health-top { display: grid; grid-template-columns: 36px minmax(0,1fr); gap: 5px 8px; }
        .gateway-mark { grid-row: 1 / span 2; width: 36px; height: 36px; border-radius: 11px; }
        .gateway-mark .icon { width: 22px; height: 22px; }
        .health-title-line { gap: 7px; flex-wrap: nowrap; }
        .health-title-line h2 { font-size: 16px; }
        .health-heading > p { display: none; }
        .health-state { gap: 6px; font-size: 12px; }
        .status-dot { width: 9px; height: 9px; }
        .health-card .last-packet { grid-column: 2; padding: 0; margin: 0; font-size: 11px; line-height: 14px; }
        .health-metrics { grid-template-columns: repeat(2, minmax(0,1fr)); gap: 6px; margin-top: 8px; }
        .metric { padding: 7px 9px; border-radius: 10px; }
        .metric-header { height: 16px; }
        .metric-header .icon { width: 15px; height: 15px; }
        .metric-value { margin-top: 2px; font-size: 16px; line-height: 19px; letter-spacing: -.2px; }
        .metric-label { margin-top: 1px; font-size: 11px; line-height: 14px; letter-spacing: 0; }
        .activity-dot { width: 7px; height: 7px; }
        .activity-chart-block { margin-top: 8px; padding-top: 6px; }
        .activity-heading { gap: 5px; margin-bottom: 3px; font-size: 11px; }
        .activity-heading .icon { width: 14px; height: 14px; }
        .activity-status { font-size: 11px; }
        .activity-chart { height: 34px; }
        .device-tools { padding: 8px; gap: 6px; margin-bottom: 0; }
        .search-box { flex-basis: 100%; }
        .search-box input { min-height: 44px; padding-block: 9px; }
        .search-box .icon { top: 11px; }
        .filters { width: 100%; flex-wrap: nowrap; overflow-x: auto; padding-bottom: 1px; }
        .filters button { width: auto; padding-inline: 11px; }
        .results-count { display: none; }
        .platform-group { margin-top: 12px; }
        .group-heading { margin-bottom: 7px; }
        .group-heading h2 { font-size: 15px; }
        .group-count { height: 22px; min-width: 22px; }
        .device-grid, .nearby-grid { gap: 9px; }
        .device-card, .nearby-card { padding: 10px; border-radius: 15px; }
        .device-card:hover, .nearby-card:hover { transform: none; }
        .device-heading { gap: 8px; }
        .device-icon { width: 36px; height: 36px; }
        .device-icon .icon { width: 21px; height: 21px; }
        .device-title h3 { font-size: 15px; }
        .device-heading > .badge { font-size: 11px; padding-inline: 8px; }
        .device-tags { gap: 5px; margin: 7px 0 6px; }
        .badge { min-height: 22px; padding-block: 2px; }
        .device-footer { gap: 7px; padding-top: 4px; }
        .signal-bars { height: 20px; }
        .signal-bar.bar-4 { height: 20px; }
        .signal-value { font-size: 13px; }
        .add-intro { padding: 10px 12px; margin-bottom: 10px; border-radius: 15px; }
        .add-intro h2 { margin-bottom: 5px; font-size: 16px; }
        .add-steps { gap: 3px; padding-left: 19px; font-size: 13.5px; line-height: 1.38; }
        .add-listening { margin-top: 8px; padding-top: 8px; }
        .kind-hint { font-size: 12px; }
        .nearby-facts { margin-top: 8px; padding-top: 7px; }
        .nearby-card .adopt-button { margin-top: 8px; }
        .add-other, .more-nearby { padding: 12px; border-radius: 15px; }
        .add-other button, .more-nearby button { width: 100%; }
        .telegram-controls { align-items: flex-start; flex-direction: column; padding: 12px; gap: 10px; }
        .telegram-actions { width: 100%; flex-wrap: wrap; }
        .telegram-actions button { flex: 1 1 105px; }
        .line-count { display: inline-flex; align-items: center; min-height: 44px; }
        .telegram-row { grid-template-columns: 50px 44px minmax(0,1fr) 66px; gap: 6px; height: 88px; padding: 10px 8px; }
        .telegram-time { font-size: 11px; }
        .rorg-chip { width: 44px; font-size: 10px; }
        .telegram-rssi { font-size: 12px; }
        .telegram-summary { font-size: 12px; gap: 5px; }
        .simulated { padding-inline: 5px; font-size: 9px; letter-spacing: 0; }
        .simulated-icon { width: 11px; height: 11px; }
        .telegram-meta { font-size: 12px; }
        .gateway-card { padding: 16px; }
        .facts { grid-template-columns: minmax(90px,.8fr) minmax(0,1.2fr); gap: 9px 12px; }
      }
      @media (max-width: 370px) {
        .header-actions { gap: 5px; }
        .header-actions button { padding-inline: 8px; font-size: 12px; }
        .metric { padding-inline: 6px; }
        .metric-value { font-size: 14px; }
      }
      @media (prefers-reduced-motion: reduce) {
        *, *::before, *::after { animation-duration: .01ms !important; animation-iteration-count: 1 !important; transition-duration: .01ms !important; scroll-behavior: auto !important; }
        .status-dot.healthy, .listen-dot { animation: none; }
        .device-card:hover, .nearby-card:hover { transform: none; }
      }
    `;
    return style;
  }

  _render() {
    // Drawing replaces every element. Done while a finger or the mouse is
    // down, it would swallow the tap, so it waits for the release.
    if (this._pressedAt && Date.now() - this._pressedAt < PRESS_GUARD_MS) {
      if (!this._renderTimer) {
        this._renderTimer = window.setTimeout(() => {
          this._renderTimer = null;
          this._pressedAt = 0;
          this._render();
        }, PRESS_GUARD_MS);
      }
      return;
    }
    const t = this._t;
    const active = this.shadowRoot.activeElement;
    const focusKey = active?.dataset.focusKey;
    const selectionStart = active?.selectionStart;
    const selectionEnd = active?.selectionEnd;
    const wrap = node("main", undefined, "wrap");
    wrap.lang = this._language;
    const header = node("header", undefined, "panel-header");
    if (this._narrow) {
      const menu = this._control("", "menu", "icon-button menu-button");
      menu.append(icon("menu"));
      menu.setAttribute("aria-label", t("menu.open"));
      menu.title = t("menu.open");
      header.append(menu);
    }
    const title = node("div", undefined, "title-block");
    title.append(node("h1", t("title")), node("p", t("subtitle"), "subtitle"));
    const actions = node("div", undefined, "header-actions");
    if (this._tab !== "nearby") {
      const add = node("button", undefined, "primary with-icon add-shortcut");
      add.type = "button";
      add.dataset.tab = "nearby";
      add.dataset.shortcut = "true";
      add.dataset.focusKey = "add-shortcut";
      add.append(icon("plus"), node("span", t("action.add")));
      add.title = t("action.add.title");
      actions.append(add);
    }
    const privacyAction = t(this._anonymize ? "privacy.show" : "privacy.hide");
    const privacyState = t(this._anonymize ? "privacy.masked" : "privacy.visible");
    const privacy = this._control("", "privacy", "privacy-toggle");
    privacy.append(
      icon(this._anonymize ? "eye" : "eyeOff"),
      node("span", privacyAction, "privacy-label"),
      node("span", privacyState, "privacy-state")
    );
    privacy.title = t("privacy.title");
    privacy.setAttribute("aria-pressed", String(!this._anonymize));
    privacy.setAttribute("aria-label", t("privacy.aria", { action: privacyAction, state: privacyState }));
    const refresh = this._control("", "refresh", "icon-button refresh-button");
    refresh.append(icon("refresh"));
    refresh.setAttribute("aria-label", t(this._loading ? "refreshing" : "refresh"));
    refresh.title = t(this._loading ? "refreshing" : "refresh");
    refresh.disabled = this._loading;
    actions.append(privacy, refresh);
    header.append(title, actions);
    wrap.append(header);

    if (this._error) {
      const error = node("p", this._error, "error");
      error.setAttribute("role", "alert");
      wrap.append(error);
    }
    if (this._notice) {
      const notice = node("p", this._notice, "notice");
      notice.setAttribute("role", "status");
      wrap.append(notice);
    }

    const nav = node("nav", undefined, "tabs");
    nav.setAttribute("role", "tablist");
    nav.setAttribute("aria-label", t("tabs.aria"));
    for (const tab of TABS) {
      const button = node("button");
      button.type = "button";
      button.dataset.tab = tab;
      button.dataset.focusKey = `tab:${tab}`;
      button.id = `tab-${tab}`;
      button.setAttribute("role", "tab");
      button.setAttribute("aria-selected", String(this._tab === tab));
      button.setAttribute("aria-controls", `panel-${tab}`);
      button.tabIndex = this._tab === tab ? 0 : -1;
      button.append(icon(tab), node("span", t(`tab.${tab}`)));
      nav.append(button);
    }
    wrap.append(nav);

    if (this._snapshot) {
      if (this._tab === "gateway") this._renderHealth(wrap);
      else this._renderStatus(wrap);
    }
    const panel = node("section", undefined, "tab-panel");
    panel.id = `panel-${this._tab}`;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", `tab-${this._tab}`);
    if (!this._snapshot) {
      if (this._loading) {
        panel.append(this._empty(t("loading.title"), t("loading.text")));
      } else {
        const open = this._control(t("add.other.open"), "commissioning", "primary-outline", "nodata-open");
        open.title = t("add.other.open.title");
        panel.append(this._empty(t("nodata.title"), t("nodata.text"), open));
      }
    } else if (this._tab === "devices") {
      this._renderDevices(panel);
    } else if (this._tab === "nearby") {
      this._renderAdd(panel);
    } else if (this._tab === "telegrams") {
      this._renderTelegrams(panel);
    } else {
      this._renderGateway(panel);
    }
    wrap.append(panel);
    if (!this._styleElement) this._styleElement = this._styles();
    if (!this._liveRegion) {
      this._liveRegion = node("div", undefined, "sr-only");
      this._liveRegion.setAttribute("role", "status");
      this._liveRegion.setAttribute("aria-live", "polite");
    }
    this.shadowRoot.replaceChildren(this._styleElement, wrap, this._liveRegion);

    if (focusKey) {
      const replacement = [...this.shadowRoot.querySelectorAll("[data-focus-key]")]
        .find((element) => element.dataset.focusKey === focusKey);
      if (replacement) {
        replacement.focus({ preventScroll: true });
        if (replacement.matches("input") && selectionStart !== null && selectionEnd !== null) {
          replacement.setSelectionRange(selectionStart, selectionEnd);
        }
      }
    }
  }

  _configuredDevices() {
    return this._snapshot.devices.map((device) => ({ ...device, configured: true }));
  }

  // One line on every tab but Gateway: is the dongle alive, when did it last
  // hear something, how many devices, how many of them need a look.
  _renderStatus(parent) {
    const t = this._t;
    const gateway = this._snapshot.gateway;
    const context = this._healthContext();
    const healthy = context.gatewayHealthy;
    const devices = this._configuredDevices();
    const bar = node("section", undefined, `card status-bar${healthy ? "" : " offline"}`);
    bar.setAttribute("aria-label", t("status.aria"));
    const main = node("span", undefined, `status-main${healthy ? " healthy" : ""}`);
    const dot = node("span", undefined, `status-dot${healthy ? " healthy" : ""}`);
    dot.setAttribute("aria-hidden", "true");
    main.append(dot, node("span", t(healthy ? "status.online" : "status.offline")));
    bar.append(main);
    if (healthy) bar.append(this._relative(gateway.last_packet_at, "packet", "last-packet"));
    const counts = node("span", undefined, "status-counts");
    // While adding a device only the dongle matters: the line stays short.
    if (this._tab !== "nearby") counts.append(node("span", plural(t, "status.devices", devices.length)));
    if (this._tab !== "nearby" && healthy && devices.length) {
      const now = Date.now();
      const attention = devices.filter((device) => needsAttention(device, now, context)).length;
      if (attention) {
        const show = this._control("", "attention", "status-attention");
        show.append(icon("alert"), node("span", plural(t, "status.attention", attention)));
        show.title = t("status.attention.show");
        counts.append(show);
      } else {
        const fine = node("span", undefined, "status-fine");
        fine.append(icon("check"), node("span", t("status.attention.none")));
        counts.append(fine);
      }
    }
    if (counts.childNodes.length) bar.append(counts);
    if (!healthy) bar.append(node("p", t("gateway.down.text"), "status-help"));
    parent.append(bar);
  }

  _renderHealth(parent) {
    const t = this._t;
    const gateway = this._snapshot.gateway;
    const healthy = Boolean(gateway.available && gateway.worker_alive);
    const observed = this._snapshot.nearby.length ? this._snapshot.nearby : this._snapshot.devices;
    const active = this._snapshot.devices.filter((device) => freshness(device.last_seen).active).length;
    const nearby = this._snapshot.nearby.filter((row) => !row.configured).length;
    const configured = this._snapshot.devices.length;
    const average = averageRssi(observed);
    const metrics = [
      {
        icon: "devices",
        value: this._number(configured + nearby),
        label: t("metric.entries"),
        detail: t("metric.entries.detail", { configured, nearby }),
        tone: "neutral",
      },
      {
        icon: "activity",
        value: this._number(active),
        label: t("metric.active"),
        detail: t("metric.active.detail"),
        tone: "neutral",
        activity: active > 0,
      },
      {
        icon: "packets",
        value: this._number(gateway.received_radio_packets),
        label: t("metric.packets"),
        detail: t("metric.packets.detail"),
        tone: "neutral",
      },
      {
        icon: "signal",
        value: rssi(average),
        label: t("metric.signal", { label: signalLabel(average, t) }),
        detail: t("metric.signal.detail"),
        tone: signalTone(average),
      },
    ];
    const card = node("section", undefined, "card health-card");
    card.setAttribute("aria-label", t("gateway.health"));
    const top = node("div", undefined, "health-top");
    const mark = node("span", undefined, "gateway-mark");
    mark.append(icon("gateway"));
    const heading = node("div", undefined, "health-heading");
    const titleLine = node("div", undefined, "health-title-line");
    titleLine.append(node("h2", t("gateway.title")));
    const status = node("span", undefined, `health-state${healthy ? " healthy" : ""}`);
    status.append(
      node("span", undefined, `status-dot${healthy ? " healthy" : ""}`),
      node("span", t(healthy ? "gateway.online" : "gateway.attention"))
    );
    status.firstChild.setAttribute("aria-hidden", "true");
    titleLine.append(status);
    heading.append(
      titleLine,
      node("p", healthy
        ? t("gateway.healthy")
        : `${t(gateway.available ? "gateway.radio.ok" : "gateway.radio.down")} · ${t(gateway.worker_alive ? "gateway.worker.alive" : "gateway.worker.stopped")}`)
    );
    top.append(mark, heading, this._relative(gateway.last_packet_at, "packet", "last-packet"));
    card.append(top);
    const grid = node("div", undefined, "health-metrics");
    for (const item of metrics) {
      const metric = node("div", undefined, `metric tone-${item.tone}`);
      metric.setAttribute("aria-label", `${item.value} ${item.label} · ${item.detail}`);
      const metricHeader = node("span", undefined, "metric-header");
      metricHeader.append(icon(item.icon));
      if (item.activity !== undefined) {
        const dot = node("span", undefined, `activity-dot${item.activity ? " active" : ""}`);
        dot.setAttribute("aria-hidden", "true");
        metricHeader.append(dot);
      }
      metric.append(
        metricHeader,
        node("strong", item.value, "metric-value"),
        node("span", item.label, "metric-label"),
        node("span", item.detail, "metric-detail")
      );
      grid.append(metric);
    }
    card.append(grid, this._activityChart());
    parent.append(card);
  }

  _activityChart() {
    const t = this._t;
    const container = node("section", undefined, "activity-chart-block");
    container.setAttribute("aria-label", t("chart.aria"));
    const data = activityBuckets(this._activitySamples);
    const heading = node("div", undefined, "activity-heading");
    heading.append(
      icon("activity"),
      node("span", t("chart.heading")),
      node("span", t(data.ready ? "chart.ready" : "chart.collecting"), "activity-status")
    );
    container.append(heading);
    if (!data.ready) return container;
    const chart = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    chart.setAttribute("class", "activity-chart");
    chart.setAttribute("viewBox", "0 0 600 54");
    chart.setAttribute("preserveAspectRatio", "none");
    chart.setAttribute("role", "img");
    chart.setAttribute("aria-label", t("chart.label", { value: data.values.at(-1) }));
    const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
    title.textContent = t("chart.title");
    chart.append(title);
    const maximum = Math.max(1, ...data.values);
    data.values.forEach((value, index) => {
      const bar = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      const height = value > 0 ? Math.max(2, value / maximum * 48) : 2;
      bar.setAttribute("x", String(index * 20 + 2));
      bar.setAttribute("y", String(52 - height));
      bar.setAttribute("width", "16");
      bar.setAttribute("height", String(height));
      bar.setAttribute("rx", "2");
      bar.setAttribute("class", `activity-bar${value > 0 ? "" : " empty"}`);
      const barTitle = document.createElementNS("http://www.w3.org/2000/svg", "title");
      barTitle.textContent = t("chart.bar", { minutes: 30 - index, value });
      bar.append(barTitle);
      chart.append(bar);
    });
    const baseline = document.createElementNS("http://www.w3.org/2000/svg", "line");
    baseline.setAttribute("x1", "0");
    baseline.setAttribute("x2", "600");
    baseline.setAttribute("y1", "52.5");
    baseline.setAttribute("y2", "52.5");
    baseline.setAttribute("class", "activity-baseline");
    chart.append(baseline);
    container.append(chart);
    return container;
  }

  // The Devices tab lists the devices of this installation and nothing else.
  // Transmitters that are not configured, a neighbour's very often, are one
  // line at the bottom and live in the Add tab.
  _renderDevices(parent) {
    const t = this._t;
    const now = Date.now();
    const context = this._healthContext();
    const allEntries = this._configuredDevices();
    const entries = filterEntries(allEntries, this._query, this._filter, now, context);
    const attention = context.gatewayHealthy
      ? allEntries.filter((device) => needsAttention(device, now, context)).length
      : 0;
    if (allEntries.length) {
      const tools = node("section", undefined, "card device-tools");
      const search = node("div", undefined, "search-box");
      const inputId = "enocean-device-search";
      const label = node("label", t("search.label"), "sr-only");
      label.htmlFor = inputId;
      const input = node("input");
      input.id = inputId;
      input.type = "search";
      input.value = this._query;
      input.placeholder = t("search.placeholder");
      input.autocomplete = "off";
      input.dataset.search = "true";
      input.dataset.focusKey = "device-search";
      search.append(label, icon("search"), input);
      const filters = node("div", undefined, "filters");
      filters.setAttribute("role", "group");
      filters.setAttribute("aria-label", t("filter.aria"));
      for (const filter of FILTERS) {
        const text = filter === "attention" && attention
          ? `${t("filter.attention")} (${attention})`
          : t(`filter.${filter}`);
        const button = node("button", text);
        button.type = "button";
        button.dataset.filter = filter;
        button.dataset.focusKey = `filter:${filter}`;
        button.setAttribute("aria-pressed", String(this._filter === filter));
        filters.append(button);
      }
      tools.append(search, filters, node("div", t("results", { shown: entries.length, total: allEntries.length }), "results-count"));
      parent.append(tools);
    }

    if (!allEntries.length) {
      const add = node("button", undefined, "primary with-icon");
      add.type = "button";
      add.dataset.tab = "nearby";
      add.dataset.shortcut = "true";
      add.dataset.focusKey = "empty-add";
      add.append(icon("plus"), node("span", t("action.add")));
      parent.append(this._empty(t("empty.devices.title"), t("empty.devices.text"), add));
    } else if (!entries.length) {
      const onlyAttention = this._filter === "attention" && !this._query.trim();
      parent.append(this._empty(
        t(onlyAttention ? "empty.attention.title" : "empty.filtered.title"),
        t(onlyAttention ? "empty.attention.text" : "empty.filtered.text")
      ));
    } else {
      const groups = new Map();
      for (const device of entries) {
        const key = deviceGroup(device);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(device);
      }
      const rank = (key) => (GROUP_ORDER.includes(key) ? GROUP_ORDER.indexOf(key) : GROUP_ORDER.length);
      const sortedGroups = [...groups.entries()].sort((left, right) => rank(left[0]) - rank(right[0]));
      for (const [group, devices] of sortedGroups) {
        const section = node("section", undefined, "platform-group");
        const heading = node("div", undefined, "group-heading");
        heading.append(
          node("h2", t(GROUP_ORDER.includes(group) ? `group.${group}` : "group.other")),
          node("span", devices.length, "group-count")
        );
        const grid = node("div", undefined, "device-grid");
        for (const device of sortDevices(devices, now, context, this._locale)) {
          grid.append(this._deviceCard(device, now, context));
        }
        section.append(heading, grid);
        parent.append(section);
      }
    }

    const foreign = this._snapshot.nearby.filter((row) => !row.configured).length;
    if (foreign && allEntries.length) {
      const more = node("section", undefined, "card more-nearby");
      more.append(node("p", plural(t, "devices.unconfigured", foreign)));
      more.append(this._control(t("devices.unconfigured.action"), "see-nearby", "", "see-nearby"));
      parent.append(more);
    }
  }

  _deviceCard(device, now, context) {
    const t = this._t;
    const health = deviceHealth(device, now, context);
    const accent = health.level === "critical" || health.level === "warning" ? health.level : "neutral";
    const card = node("article", undefined, `card device-card accent-${accent}`);
    const heading = node("div", undefined, "device-heading");
    const deviceMark = node("span", undefined, "device-icon");
    deviceMark.append(icon(deviceIcon(device.platforms, device.eep, device.device_class)));
    const title = node("div", undefined, "device-title");
    title.append(node("h3", device.name));
    const sender = this._identifier(device.sender);
    if (sender) title.append(sender);
    heading.append(deviceMark, title);
    const channels = deviceChannels(device);
    const multiChannel = channels.length > 1;
    if (multiChannel) {
      heading.append(this._badge(t("channel.count", { n: channels.length }), "neutral", "channel-count"));
    } else {
      const state = stateDisplay(device, now, t);
      heading.append(this._badge(state.text, state.tone, `state-value${state.stale ? " is-stale" : ""}`));
    }
    card.append(heading);

    const tags = node("div", undefined, "device-tags");
    tags.append(this._relative(device.last_seen, reportsByItself(device) ? "seen" : "used", "badge freshness"));
    if (device.eep) tags.append(this._badge(device.eep, "neutral", "eep"));
    const repeater = repeaterLabel(device.last_repeater_count, t);
    if (repeater) tags.append(this._badge(repeater, "neutral", "hop-badge"));
    if (device.packet_count) {
      tags.append(this._badge(
        plural(t, "packets", device.packet_count, { n: this._number(device.packet_count) }),
        "neutral",
        "count-badge"
      ));
    }
    card.append(tags);
    if (multiChannel) card.append(this._channelList(device, channels));
    // With the dongle down every device is unavailable for the same reason,
    // which the status line gives once.
    const note = health.reason === "gateway_down" ? null : healthNote(health, t);
    if (note) {
      const line = node("p", undefined, `health-note level-${health.level}`);
      if (accent !== "neutral") line.append(icon("alert"));
      line.append(node("span", note));
      card.append(line);
    }
    const footer = node("div", undefined, "device-footer");
    footer.append(this._signal(device.last_rssi_dbm, true));
    if (device.entity_id && !multiChannel) {
      const more = this._control(t("details"), "more-info", "details-button", `more-info:${device.entity_id}`);
      more.dataset.entityId = device.entity_id;
      more.setAttribute("aria-label", t("details.aria", { name: device.name }));
      footer.append(more);
    }
    card.append(footer);
    return card;
  }

  // The Add tab. Nothing here sends radio or opens a learning window: it
  // shows what the dongle heard by itself since the tab was opened.
  _renderAdd(parent) {
    const t = this._t;
    const snapshot = this._snapshot;
    const ready = this._addBaseline !== null;
    const healthy = this._healthContext().gatewayHealthy;
    const split = addTabRows(
      snapshot.nearby,
      ready ? this._addBaseline : addBaseline(snapshot.nearby),
      this._addOrder
    );
    this._addOrder = split.order;
    const received = ready
      ? Math.max(0, (snapshot.gateway.received_radio_packets || 0) - (this._addPacketsAtOpen || 0))
      : 0;

    const intro = node("section", undefined, "card add-intro");
    const steps = node("ol", undefined, "add-steps");
    steps.append(node("li", t("add.intro.step1")), node("li", t("add.intro.step2")), node("li", t("add.intro.step3")));
    intro.append(node("h2", t("add.intro.title")), steps);
    const listening = node("div", undefined, "add-listening");
    if (healthy) {
      const dot = node("span", undefined, "listen-dot");
      dot.setAttribute("aria-hidden", "true");
      listening.append(
        dot,
        node("strong", t("add.listening")),
        node("span", plural(t, "add.since", received, { n: this._number(received) }), "add-since")
      );
    } else {
      listening.append(node("span", t("add.offline"), "bad"));
    }
    intro.append(listening);
    parent.append(intro);

    const section = node("section", undefined, "add-section");
    section.setAttribute("aria-label", t("add.live.aria"));
    const heading = node("div", undefined, "group-heading");
    heading.append(node("h2", t("add.live.title")), node("span", split.live.length, "group-count"));
    if (healthy && (split.live.length || received)) {
      const restart = this._control(t("add.restart"), "add-restart", "restart-button");
      restart.title = t("add.restart.title");
      heading.append(restart);
    }
    section.append(heading);
    if (!split.live.length) {
      const waiting = this._empty(t("add.live.empty.title"), t("add.live.empty.text"));
      waiting.classList.add("add-waiting");
      section.append(waiting);
    } else {
      const grid = node("div", undefined, "nearby-grid");
      const shown = {};
      let fresh = 0;
      for (const [index, row] of split.live.entries()) {
        const key = nearbyKey(row);
        const before = this._addShown[key];
        shown[key] = row.heard;
        if (!row.configured) fresh += 1;
        grid.append(this._liveCard(row, index, before === undefined || row.heard > before));
      }
      this._addShown = shown;
      section.append(grid);
      if (fresh > this._addAnnounced && this._liveRegion) {
        this._liveRegion.textContent = plural(t, "add.announce", fresh);
      }
      this._addAnnounced = fresh;
    }
    parent.append(section);

    const other = node("section", undefined, "card add-other");
    other.append(node("h2", t("add.other.title")));
    const ways = node("div", undefined, "add-other-grid");
    for (const way of ["pair", "id"]) {
      const item = node("div", undefined, "add-other-item");
      item.append(node("h3", t(`add.other.${way}.title`)), node("p", t(`add.other.${way}.text`)));
      ways.append(item);
    }
    const open = this._control(t("add.other.open"), "commissioning", "primary-outline", "add-open-integration");
    open.title = t("add.other.open.title");
    other.append(ways, open);
    parent.append(other);

    if (split.earlier.length) {
      const older = node("details", undefined, "card add-older");
      older.open = this._olderOpen;
      older.addEventListener("toggle", () => {
        this._olderOpen = older.open;
      });
      const summary = node("summary", plural(t, "add.older", split.earlier.length));
      summary.dataset.focusKey = "add-older";
      const body = node("div", undefined, "older-body");
      body.append(node("p", t("add.older.hint")));
      const grid = node("div", undefined, "nearby-grid");
      for (const [index, row] of split.earlier.entries()) grid.append(this._earlierCard(row, index));
      body.append(grid);
      older.append(summary, body);
      parent.append(older);
    }
  }

  _nearbyFacts(row) {
    const t = this._t;
    const facts = node("div", undefined, "nearby-facts");
    facts.append(this._signal(row.last_rssi_dbm, true), this._relative(row.last_seen, "ago", "heard-ago"));
    const repeater = repeaterLabel(row.last_repeater_count, t);
    if (repeater) facts.append(node("span", repeater));
    return facts;
  }

  // A transmitter heard since the tab was opened. One of the user's own
  // devices says so under its name and offers nothing to add.
  _liveCard(row, index, reacted) {
    const t = this._t;
    const known = Boolean(row.configured);
    const kind = transmitterKind(row.rorgs);
    const card = node("article", undefined, `card nearby-card live${known ? " known" : ""}${reacted ? " reacted" : ""}`);
    const heading = node("div", undefined, "device-heading");
    const mark = node("span", undefined, "device-icon");
    mark.append(icon(known ? "check" : KIND_ICONS[kind]));
    const title = node("div", undefined, "device-title");
    title.append(node("h3", known ? (row.name || t("add.card.known")) : t("add.card.new")));
    const sender = this._identifier(row.sender);
    if (sender) title.append(sender);
    if (!known) title.append(node("p", t(`add.kind.${kind}`), "kind-hint"));
    heading.append(mark, title, this._badge(
      plural(t, "add.card.count", row.heard, { n: this._number(row.heard) }),
      known ? "neutral" : "good",
      "heard-count"
    ));
    card.append(heading);
    if (known) {
      card.append(node("p", t("add.card.known.text"), "card-note"));
    } else if (asksForPairing(row.rorgs)) {
      card.append(node("p", t("add.card.pairing"), "pairing-hint"));
    } else if (signalLevel(row.last_rssi_dbm) === 1) {
      card.append(node("p", t("add.card.weak"), "pairing-hint"));
    }
    card.append(this._nearbyFacts(row));
    if (!known) {
      // A far transmitter is more likely a neighbour's: its button is quieter.
      const adopt = this._control(
        t("add.card.add"),
        "adopt",
        `${signalLevel(row.last_rssi_dbm) === 1 ? "" : "primary "}adopt-button`,
        `adopt:${nearbyKey(row)}`
      );
      adopt.setAttribute("aria-label", t("add.card.add.aria", { n: index + 1 }));
      this._adoptTarget(adopt, row);
      card.append(adopt);
    }
    return card;
  }

  // A transmitter that is not configured and was only heard before the tab
  // was opened: very often a neighbour's. Kept for those who look for one.
  _earlierCard(row, index) {
    const t = this._t;
    const kind = transmitterKind(row.rorgs);
    const card = node("article", undefined, "card nearby-card");
    const heading = node("div", undefined, "device-heading");
    const mark = node("span", undefined, "device-icon");
    mark.append(icon(KIND_ICONS[kind]));
    const title = node("div", undefined, "device-title");
    title.append(node("h3", t(`add.short.${kind}`)));
    const sender = this._identifier(row.sender);
    if (sender) title.append(sender);
    heading.append(mark, title);
    card.append(heading);
    const tags = node("div", undefined, "device-tags");
    for (const rorg of row.rorgs || []) tags.append(this._badge(rorgName(rorg), "neutral", "rorg-badge"));
    tags.append(this._badge(
      plural(t, "add.card.total", row.packet_count || 0, { n: this._number(row.packet_count || 0) }),
      "neutral",
      "count-badge"
    ));
    card.append(tags, this._nearbyFacts(row));
    const key = nearbyKey(row);
    const adopt = this._control(t("add.card.add"), "adopt", "adopt-button", `adopt-earlier:${key || index}`);
    this._adoptTarget(adopt, row);
    card.append(adopt);
    return card;
  }

  _renderTelegrams(parent) {
    const t = this._t;
    const card = node("section", undefined, "card telegram-shell");
    const controls = node("div", undefined, "telegram-controls");
    const heading = node("div", undefined, "telegram-heading");
    const title = node("div", undefined, "telegram-title");
    title.append(
      node("span", undefined, `stream-dot${this._streamActive ? " active" : ""}`),
      node("h2", t("stream.title")),
      this._badge(
        t(this._streamActive ? "stream.receiving" : this._streamStarting ? "stream.starting" : "stream.stopped"),
        this._streamActive ? "good" : "neutral"
      )
    );
    title.firstChild.setAttribute("aria-hidden", "true");
    const subtitle = t(this._streamActive ? "stream.subtitle.on" : "stream.subtitle.off", {
      max: MAX_TELEGRAMS,
      ids: t(this._anonymize ? "stream.ids.masked" : "stream.ids.visible"),
    });
    heading.append(title, node("p", subtitle));
    const actions = node("div", undefined, "telegram-actions");
    actions.append(node("span", t("stream.lines", { n: this._telegrams.length, max: MAX_TELEGRAMS }), "line-count"));
    const clear = this._control(t("stream.clear"), "clear");
    clear.disabled = !this._telegrams.length;
    const toggle = this._control(
      t(this._streamStarting ? "stream.starting.button" : this._streamActive ? "stream.stop" : "stream.start"),
      "stream",
      this._streamActive ? "primary-outline" : "primary"
    );
    toggle.disabled = this._streamStarting;
    toggle.setAttribute("aria-pressed", String(this._streamActive));
    actions.append(clear, toggle);
    controls.append(heading, actions);
    card.append(controls);

    if (!this._telegrams.length) {
      const empty = this._empty(
        t(this._streamActive ? "stream.empty.on.title" : "stream.empty.off.title"),
        t(this._streamActive ? "stream.empty.on.text" : "stream.empty.off.text", { max: MAX_TELEGRAMS })
      );
      empty.classList.add("telegram-empty");
      card.append(empty);
    } else {
      const list = node("div", undefined, "telegram-list");
      list.setAttribute("aria-label", t("stream.list"));
      const visibleKeys = new Set();
      for (const record of [...this._telegrams].reverse()) {
        const key = `${record.received_at}|${record.sender}|${record.summary}|${record.rorg}`;
        const isNew = !this._telegramKeys.has(key);
        visibleKeys.add(key);
        list.append(this._telegramRow(record, isNew));
      }
      this._telegramKeys = visibleKeys;
      card.append(list);
    }
    parent.append(card);
  }

  _telegramRow(record, isNew) {
    const t = this._t;
    const rorg = rorgName(record.rorg);
    const row = node("article", undefined, `telegram-row${isNew ? " is-new" : ""}`);
    row.append(node("time", shortTime(record.received_at), "telegram-time"));
    row.firstChild.dateTime = record.received_at || "";
    row.append(node("span", rorg, `rorg-chip rorg-${rorg.toLowerCase()}`));
    const main = node("div", undefined, "telegram-main");
    const summary = node("div", undefined, "telegram-summary");
    // The summary is the decoder's own text and stays as the backend wrote it.
    const summaryText = node("strong", record.summary || t("telegram.default"));
    summaryText.title = record.summary || t("telegram.default");
    summary.append(summaryText);
    if (record.simulated) {
      const simulated = this._badge(t("telegram.simulated"), "simulated", "simulated");
      simulated.prepend(icon("simulated", "simulated-icon"));
      summary.append(simulated);
    }
    main.append(summary);
    const metaParts = [];
    const sender = this._identifier(record.sender);
    if (sender) metaParts.push(sender.textContent);
    metaParts.push(
      record.eep || t("telegram.no_eep"),
      telegramData(record, t),
      telegramHopLabel(record.repeater_count, t)
    );
    const meta = node("div", metaParts.join("  ·  "), "telegram-meta");
    meta.title = metaParts.join("  ·  ");
    main.append(meta);
    const strength = node("span", rssi(record.rssi_dbm), `telegram-rssi tone-${signalTone(record.rssi_dbm)}`);
    const accessible = signalLevel(record.rssi_dbm)
      ? t("signal.aria", { label: signalLabel(record.rssi_dbm, t), value: rssi(record.rssi_dbm) })
      : t("signal.none");
    strength.setAttribute("role", "img");
    strength.setAttribute("aria-label", accessible);
    strength.title = accessible;
    row.append(main, strength);
    return row;
  }

  _fact(list, label, value, className) {
    list.append(node("dt", label), node("dd", value, className));
  }

  _renderGateway(parent) {
    const t = this._t;
    const gateway = this._snapshot.gateway;
    const grid = node("div", undefined, "gateway-grid");
    if (!(gateway.available && gateway.worker_alive)) {
      const help = node("section", undefined, "card gateway-card gateway-help");
      help.append(node("h2", t("gateway.down.title")), node("p", t("gateway.down.text")));
      grid.append(help);
    }
    const identity = node("section", undefined, "card gateway-card");
    identity.append(node("h2", t("gateway.serial")));
    const facts = node("dl", undefined, "facts");
    this._fact(facts, t("gateway.availability"), t(gateway.available ? "gateway.available" : "gateway.unavailable"), gateway.available ? "ok" : "bad");
    this._fact(facts, t("gateway.worker"), t(gateway.worker_alive ? "gateway.running" : "gateway.stopped"), gateway.worker_alive ? "ok" : "bad");
    if (gateway.base_id && gateway.base_id !== MASKED) this._fact(facts, t("gateway.base_id"), gateway.base_id);
    this._fact(facts, t("gateway.application"), gateway.app_version || t("gateway.not_read"));
    this._fact(facts, t("gateway.api"), gateway.api_version || t("gateway.not_read"));
    this._fact(facts, t("gateway.chip"), gateway.chip_version || t("gateway.not_read"));
    this._fact(facts, t("gateway.description"), gateway.app_description || t("gateway.not_read"));
    identity.append(facts);
    grid.append(identity);

    const radio = node("section", undefined, "card gateway-card");
    radio.append(node("h2", t("gateway.radio")));
    const radioFacts = node("dl", undefined, "facts");
    this._fact(radioFacts, t("gateway.repeater"), gateway.repeater
      ? t("gateway.repeater.value", { state: t(gateway.repeater.enabled ? "gateway.on" : "gateway.off"), level: gateway.repeater.level })
      : t("gateway.not_read"));
    this._fact(radioFacts, t("gateway.received"), this._number(gateway.received_radio_packets));
    this._fact(radioFacts, t("gateway.last_packet"), time(gateway.last_packet_at, t, this._locale));
    this._fact(radioFacts, t("gateway.last_error"), gateway.last_error || t("gateway.none"));
    this._fact(radioFacts, t("gateway.simulation"), t(this._snapshot.simulation_allowed ? "gateway.simulation.on" : "gateway.simulation.off"));
    this._fact(radioFacts, t("gateway.buffer"), `${this._snapshot.stream.size} / ${MAX_TELEGRAMS}`);
    radio.append(radioFacts, node("p", t("gateway.note"), "gateway-note"));
    grid.append(radio);
    parent.append(grid);
  }
}

customElements.define("enocean-custom-panel", EnOceanCustomPanel);

// CommonJS export is inert in the browser and lets the repository test pure
// presentation helpers without adding a DOM emulator or a build dependency.
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    MAX_TELEGRAMS,
    INTEGRATION_PAGE,
    STRINGS,
    TABS,
    FILTERS,
    panelLanguage,
    translator,
    plural,
    adoptableSender,
    adoptableReference,
    panelMessage,
    refusalMessage,
    signalLevel,
    signalTone,
    signalLabel,
    rssi,
    repeaterLabel,
    telegramHopLabel,
    relativeTime,
    freshness,
    deviceAccent,
    stateDisplay,
    averageRssi,
    rorgName,
    transmitterKind,
    asksForPairing,
    primaryPlatform,
    deviceIcon,
    deviceGroup,
    deviceChannels,
    channelLabel,
    channelStateDisplay,
    reportsByItself,
    deviceHealth,
    needsAttention,
    healthNote,
    sortDevices,
    silenceNote,
    filterEntries,
    addBaseline,
    addTabRows,
    snapshotSignature,
    recordActivitySample,
    activityBuckets,
  };
}
