// The panel registry. To add a panel: write a module that exports
//   { id, area, order?, mount(app) -> HTMLElement }
// and list it here. `area` places it on the board (see .board in app.css);
// panels sharing an area stack vertically in `order`. An unknown area makes
// the panel span the full width at the end of the board.

import vitals from "./vitals.js";
import resume from "./resume.js";
import history from "./history.js";
import brief from "./brief.js";
import processes from "./processes.js";
import cores from "./cores.js";
import signals from "./signals.js";
import activity from "./activity.js";
import advisor from "./advisor.js";
import storage from "./storage.js";

export default [vitals, resume, history, brief, processes, cores, signals, activity, advisor, storage];
