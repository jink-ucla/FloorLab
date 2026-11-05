/* FloorLab front door: a friendly cartoon warehouse drawn as inline SVG.
 * A picker pushes a cart along the aisle and boxes hop from the shelves into it; two little forklifts take a pallet
 * of boxes from a shelf, carry it along the aisle and lift it into the truck. The packer turns the cart's boxes into
 * parcels and the parcels ride the conveyor into the truck. The wall clock follows the real simulated day shown
 * just below it. Decorative only (aria-hidden): every word on the page stays in the page.
 * Light on a slow laptop: a few SVG transforms per frame, nothing moves while the drawing is off screen, the tab is
 * hidden, the visitor pressed Pause, or the system asks for less motion. No dependencies, no network. */
(function (global) {
  "use strict";
  var doc = global.document;
  var NS = "http://www.w3.org/2000/svg";
  var VIEW_WIDE = "0 0 680 460";
  var VIEW_BAND = "40 200 640 196";   /* narrow screens: the aisle, the pack table and the truck as one band */
  var BAND_MQ = "(max-width: 900px)";  /* the same width as the one-column layout in app.css */
  var BOX = ["#ff8a6b", "#ffc94d", "#5cc8a1", "#6fa8ff", "#b4a5ff", "#ff9ec4"];
  var SHELF_X = [120, 214, 308];          /* left edge of each shelving unit (76 wide) */
  var BOARD_Y = [214, 254, 294, 326];     /* the boards boxes sit on */
  var SLOT_DX = [12, 30, 48];             /* a box's left edge inside a unit; boxes are 16 wide */
  /* the picker, then the two forklifts on a back and a front lane far enough apart that a pass reads as one forklift
   * behind the other */
  var LANES = [{ y: 362, s: 0.82 }, { y: 370, s: 0.86 }, { y: 394, s: 1.04 }];
  var LIFT_GAP = 112;                     /* how close a forklift follows the other one */
  var PACK_STOP = 356;                    /* where a picker parks the cart by the packing table */
  var TABLE_SPOTS = [404, 418, 432];      /* boxes waiting on the table */
  var CONVEYOR_END = 540;
  var TRUCK_IN = { x: 556, y: 342 };
  var DOCK_STOP = 476;                    /* where a forklift stops at the truck (its forks reach the truck's open back) */
  /* where the three boxes of a pallet sit, in the forklift's own drawing (bottom centre of each box) */
  var LIFT_BOX = [{ x: 48, y: -10.5 }, { x: 62, y: -10.5 }, { x: 55, y: -21.5 }];

  function rnd(a, b) { return a + Math.random() * (b - a); }
  function easeInOut(t) { return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; }
  function easeOutBack(t) { var c = 1.6; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); }
  function f1(x) { return Math.round(x * 10) / 10; }

  /* ------------------------------------------------------------------ the drawing */
  function boxMarkup(x, y, w, h, c, attrs) {
    return '<g ' + (attrs || "") + '><rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="3" fill="' + c +
      '"/><rect x="' + (x + w / 2 - 2) + '" y="' + y + '" width="4" height="' + h + '" fill="#fff" opacity=".5"/></g>';
  }
  /* the drift is a CSS animation on the outer group; the place and size sit on the inner one */
  function cloud(x, y, s, cls) {
    var puffs = '<rect x="-34" y="-6" width="76" height="20" rx="10"/><circle cx="-12" cy="-6" r="14"/>' +
      '<circle cx="10" cy="-12" r="18"/><circle cx="28" cy="-2" r="11"/>';
    return '<g class="' + cls + '"><g transform="translate(' + x + " " + y + ") scale(" + s + ')">' +
      '<g fill="#f6dccb" transform="translate(3 4)">' + puffs + '</g><g fill="#fff">' + puffs + "</g></g></g>";
  }
  /* one picker with a cart, drawn facing right with the feet on y = 0 */
  function pickerMarkup(i, vest, skin, hair, basket) {
    return '<g class="fl-picker" data-p="' + i + '"><g class="fl-flip"><g class="fl-bob">' +
      '<ellipse cx="14" cy="1" rx="30" ry="3.2" fill="#26233a" opacity=".1"/>' +
      '<g class="fl-leg fl-leg-b"><rect x="-4.5" y="-19" width="5.5" height="18" rx="2.6" fill="#3b3550"/><rect x="-5" y="-4" width="8" height="4" rx="2" fill="#26233a"/></g>' +
      '<g class="fl-leg fl-leg-a"><rect x="0.5" y="-19" width="5.5" height="18" rx="2.6" fill="#4a4363"/><rect x="0" y="-4" width="8" height="4" rx="2" fill="#26233a"/></g>' +
      '<rect x="-8" y="-42" width="17" height="25" rx="7" fill="' + vest + '"/>' +
      '<rect x="-1.5" y="-42" width="5" height="9" rx="2" fill="#fff" opacity=".85"/>' +
      '<circle cx="0.5" cy="-51" r="8.6" fill="' + skin + '"/>' +
      '<path d="M-8.1 -51.5 A8.6 8.6 0 0 1 9.1 -51.5 Q4 -55.5 0.5 -54.5 Q-4 -54 -8.1 -51.5 Z" fill="' + hair + '"/>' +
      '<circle cx="5" cy="-50" r="1.25" fill="#26233a"/><circle cx="6" cy="-46.8" r="1.7" fill="#ff8f8f" opacity=".55"/>' +
      '<g class="fl-load">' +
      boxMarkup(20, -41, 11, 11, BOX[(i + 1) % 6], 'class="fl-ld" opacity="0"') +
      boxMarkup(32, -41, 11, 11, BOX[(i + 3) % 6], 'class="fl-ld" opacity="0"') +
      boxMarkup(26, -51, 11, 10, BOX[(i + 5) % 6], 'class="fl-ld" opacity="0"') + "</g>" +
      '<line x1="15" y1="-37" x2="18" y2="-12" stroke="#6b6580" stroke-width="2.6" stroke-linecap="round"/>' +
      '<rect x="18" y="-32" width="28" height="19" rx="4.5" fill="#fff" stroke="' + basket + '" stroke-width="2.6"/>' +
      '<line x1="24" y1="-22.5" x2="40" y2="-22.5" stroke="' + basket + '" stroke-width="1.6" opacity=".35" stroke-linecap="round"/>' +
      '<line x1="18" y1="-11" x2="46" y2="-11" stroke="#6b6580" stroke-width="2.6" stroke-linecap="round"/>' +
      '<circle cx="23" cy="-5" r="5" fill="#3b3550"/><circle cx="23" cy="-5" r="1.8" fill="#d9d4e8"/>' +
      '<circle cx="41" cy="-5" r="5" fill="#3b3550"/><circle cx="41" cy="-5" r="1.8" fill="#d9d4e8"/>' +
      '<g class="fl-arm"><line x1="2.5" y1="-36" x2="15" y2="-33" stroke="' + skin + '" stroke-width="4.2" stroke-linecap="round"/></g>' +
      "</g></g></g>";
  }
  /* a wheel that turns with the distance driven (a hub and two spokes inside a tyre) */
  function wheelMarkup(cx, cy, r) {
    return '<g class="fl-whl" data-cx="' + cx + '" data-cy="' + cy + '" data-r="' + r + '">' +
      '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="#3b3550"/>' +
      '<circle cx="' + cx + '" cy="' + cy + '" r="' + f1(r * 0.55) + '" fill="#d9d4e8"/>' +
      '<line x1="' + f1(cx - r * 0.55) + '" y1="' + cy + '" x2="' + f1(cx + r * 0.55) + '" y2="' + cy + '" stroke="#8e86ad" stroke-width="1.8" stroke-linecap="round"/>' +
      '<line x1="' + cx + '" y1="' + f1(cy - r * 0.55) + '" x2="' + cx + '" y2="' + f1(cy + r * 0.55) + '" stroke="#8e86ad" stroke-width="1.8" stroke-linecap="round"/></g>';
  }
  /* one small counterbalance forklift, drawn facing right with the wheels on y = 0: a driver under the overhead guard,
   * a mast at the front, and the forks (the .fl-car group) riding up and down it with a pallet of three boxes on them */
  function liftMarkup(i, body, accent, skin) {
    return '<g class="fl-picker fl-lift" data-p="' + i + '"><g class="fl-flip"><g class="fl-bob">' +
      '<ellipse cx="14" cy="1" rx="40" ry="3.4" fill="#26233a" opacity=".1"/>' +
      '<rect x="30" y="-64" width="4" height="62" rx="2" fill="#6b6580"/><rect x="37" y="-64" width="4" height="62" rx="2" fill="#8e86ad"/>' +
      '<rect x="29" y="-67" width="13" height="4" rx="2" fill="#6b6580"/>' +
      '<rect x="-29" y="-30" width="55" height="20" rx="8" fill="' + body + '"/>' +
      '<rect x="-32" y="-37" width="16" height="27" rx="7" fill="' + accent + '"/>' +
      '<rect x="14" y="-38" width="14" height="10" rx="4" fill="' + body + '"/>' +
      '<rect x="-12" y="-40" width="9" height="13" rx="3.5" fill="#3b3550"/>' +
      '<rect x="-9" y="-53" width="13" height="19" rx="6" fill="#5cc8a1"/>' +
      '<circle cx="-3" cy="-60" r="7.3" fill="' + skin + '"/>' +
      '<path d="M-11.2 -60.6 A8.2 8.2 0 0 1 5.2 -60.6 Z" fill="#ffd54a"/><rect x="-12.4" y="-61.4" width="19" height="2.6" rx="1.3" fill="#ffc94d"/>' +
      '<circle cx="1.2" cy="-59.4" r="1.15" fill="#26233a"/>' +
      '<line x1="4" y1="-45" x2="13" y2="-37" stroke="#3b3550" stroke-width="2.6" stroke-linecap="round"/>' +
      '<path d="M-17 -33 V-77 H19 V-36" fill="none" stroke="#3b3550" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>' +
      wheelMarkup(-14, -8, 8) + wheelMarkup(16, -9, 9) +
      '<g class="fl-car"><rect x="30" y="-15" width="9" height="17" rx="2.5" fill="#b9b3cc"/>' +
      '<rect x="38" y="-4" width="36" height="4.2" rx="2.1" fill="#6b6580"/>' +
      '<g class="fl-pal"><rect x="40" y="-10.5" width="30" height="4.5" rx="1.5" fill="#d9a066"/>' +
      '<rect x="42" y="-6.2" width="6" height="2.4" fill="#b98350"/><rect x="62" y="-6.2" width="6" height="2.4" fill="#b98350"/>' +
      boxMarkup(42, -21.5, 12, 11, BOX[(i + 1) % 6], 'class="fl-ld" opacity="0"') +
      boxMarkup(56, -21.5, 12, 11, BOX[(i + 3) % 6], 'class="fl-ld" opacity="0"') +
      boxMarkup(49, -32.5, 12, 11, BOX[(i + 5) % 6], 'class="fl-ld" opacity="0"') +
      "</g></g></g></g></g>";
  }
  function sceneMarkup() {
    var h = '<svg class="fl-art-svg" xmlns="' + NS + '" viewBox="' + VIEW_WIDE + '" focusable="false" aria-hidden="true" ' +
      'preserveAspectRatio="xMidYMid meet">';
    /* soft backdrop */
    h += '<circle cx="380" cy="238" r="222" fill="#ffe7d4"/><circle cx="92" cy="110" r="66" fill="#e5f0ff"/>' +
      '<circle cx="640" cy="196" r="34" fill="#efeaff"/>';
    h += '<g class="fl-sun"><circle cx="604" cy="72" r="38" fill="#ffe3a3" class="fl-sun-glow"/><circle cx="604" cy="72" r="24" fill="#ffc94d"/></g>';
    h += cloud(104, 96, 0.82, "fl-cloud fl-cloud-a") + cloud(474, 56, 0.72, "fl-cloud fl-cloud-b");
    /* the building: walls, a saw-tooth roof with skylights */
    h += '<rect x="8" y="384" width="668" height="24" rx="12" fill="#f3dac4"/>';
    h += '<circle cx="18" cy="378" r="13" fill="#7ccf9f"/><circle cx="36" cy="384" r="10" fill="#5cc8a1"/>';
    h += '<rect x="30" y="124" width="490" height="268" rx="18" fill="#efe9ff"/>';
    for (var t = 0; t < 4; t++) {
      var x0 = 30 + t * 122.5;
      h += '<path d="M' + x0 + ' 134 L' + x0 + ' 92 Q' + (x0 + 3) + ' 86 ' + (x0 + 10) + ' 89 L' + (x0 + 122.5) + ' 134 Z" fill="#ff9f7f"/>' +
        '<path d="M' + (x0 + 3) + ' 132 L' + (x0 + 3) + ' 97 L' + (x0 + 13) + ' 101 L' + (x0 + 13) + ' 132 Z" fill="#cfe8ff"/>';
    }
    h += '<rect x="30" y="126" width="490" height="12" rx="6" fill="#f38a68"/>';
    h += '<rect x="46" y="146" width="458" height="240" rx="12" fill="#fffaf3"/>';
    /* warm lamps */
    [150, 290, 430].forEach(function (lx) {
      h += '<path d="M' + (lx - 26) + ' 214 L' + (lx - 9) + ' 162 L' + (lx + 9) + ' 162 L' + (lx + 26) + ' 214 Z" fill="#ffe9a8" opacity=".35" class="fl-beam"/>' +
        '<line x1="' + lx + '" y1="146" x2="' + lx + '" y2="156" stroke="#b9b3cc" stroke-width="2"/>' +
        '<path d="M' + (lx - 11) + ' 164 Q' + lx + ' 150 ' + (lx + 11) + ' 164 Z" fill="#ffc94d"/>';
    });
    /* the wall clock: it shows the time of the live day below */
    h += '<g class="fl-clock"><circle cx="84" cy="190" r="19" fill="#fff" stroke="#26233a" stroke-width="3"/>' +
      '<circle cx="84" cy="176" r="1.4" fill="#26233a"/><circle cx="98" cy="190" r="1.4" fill="#26233a"/>' +
      '<circle cx="84" cy="204" r="1.4" fill="#26233a"/><circle cx="70" cy="190" r="1.4" fill="#26233a"/>' +
      '<line class="fl-hand-h" x1="84" y1="190" x2="84" y2="181" stroke="#26233a" stroke-width="3" stroke-linecap="round"/>' +
      '<line class="fl-hand-m" x1="84" y1="190" x2="84" y2="176" stroke="#ff7a59" stroke-width="2.2" stroke-linecap="round"/>' +
      '<circle cx="84" cy="190" r="2.2" fill="#26233a"/></g>';
    /* the floor of the aisle */
    h += '<path d="M46 330 H504 V374 Q504 386 492 386 H58 Q46 386 46 374 Z" fill="#f6e5d2"/>' +
      '<line x1="60" y1="352" x2="492" y2="352" stroke="#ecd3b7" stroke-width="2" stroke-dasharray="10 9" stroke-linecap="round"/>';
    /* shelving units with boxes */
    SHELF_X.forEach(function (sx, u) {
      h += '<rect x="' + sx + '" y="176" width="6" height="154" rx="3" fill="#7c6cf2"/>' +
        '<rect x="' + (sx + 70) + '" y="176" width="6" height="154" rx="3" fill="#7c6cf2"/>';
      BOARD_Y.forEach(function (by, l) {
        h += '<rect x="' + (sx - 2) + '" y="' + by + '" width="80" height="6" rx="3" fill="#a397f7"/>';
        SLOT_DX.forEach(function (dx, k) {
          var c = BOX[(u * 5 + l * 2 + k) % BOX.length];
          var hgt = 14 - ((u + l + k) % 3) * 2;
          h += boxMarkup(sx + dx, by - hgt, 16, hgt, c, 'class="fl-slot" data-u="' + u + '" data-l="' + l + '" data-k="' + k + '"');
        });
      });
    });
    /* Muse: a sparkle that floats over the floor and now and then points at a better spot */
    h += '<g class="fl-muse"><path class="fl-muse-path" d="M318 98 Q262 118 214 192" fill="none" stroke="#8b7cf6" stroke-width="2.4" ' +
      'stroke-dasharray="5 7" stroke-linecap="round"/>' +
      '<g class="fl-muse-ok"><circle cx="214" cy="192" r="11" fill="#2fbf86"/><path d="M208.5 192.5 L212.5 196.5 L219.5 188.5" fill="none" ' +
      'stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/></g>' +
      '<g class="fl-muse-star"><circle cx="318" cy="80" r="22" fill="#8b7cf6" fill-opacity=".16" class="fl-muse-glow"/>' +
      '<path d="M318 64 C320 75 323 78 334 80 C323 82 320 85 318 96 C316 85 313 82 302 80 C313 78 316 75 318 64 Z" fill="#8b7cf6"/>' +
      '<path d="M336 60 C337 64 338 65 342 66 C338 67 337 68 336 72 C335 68 334 67 330 66 C334 65 335 64 336 60 Z" fill="#b4a5ff"/>' +
      '<circle cx="318" cy="80" r="3" fill="#fff"/></g></g>';
    /* the packing table and the packer */
    h += '<g class="fl-packer"><g class="fl-packer-bob"><circle cx="448" cy="285" r="8.6" fill="#f5d0b0"/>' +
      '<path d="M439.4 284.5 A8.6 8.6 0 0 1 456.6 284.5 Q452 280.5 448 281.5 Q443 282 439.4 284.5 Z" fill="#7a4a2b"/>' +
      '<circle cx="444" cy="286" r="1.25" fill="#26233a"/><rect x="439" y="293" width="18" height="26" rx="7" fill="#ff8a6b"/>' +
      '<g class="fl-packer-arms"><line x1="441" y1="300" x2="434" y2="312" stroke="#f5d0b0" stroke-width="4" stroke-linecap="round"/>' +
      '<line x1="455" y1="300" x2="460" y2="312" stroke="#f5d0b0" stroke-width="4" stroke-linecap="round"/></g></g></g>';
    h += '<rect x="398" y="317" width="76" height="8" rx="3" fill="#ffb37a"/><rect x="402" y="325" width="68" height="42" rx="5" fill="#ffd2ad"/>' +
      '<rect x="410" y="334" width="52" height="5" rx="2.5" fill="#ffbf8f"/>';
    h += '<g class="fl-table"></g>';
    /* conveyor through the dock door */
    h += '<rect x="504" y="270" width="16" height="116" fill="#d9d1f5"/><rect x="504" y="270" width="16" height="22" fill="#b4a5ff"/>' +
      '<line x1="504" y1="279" x2="520" y2="279" stroke="#efe9ff" stroke-width="2"/><line x1="504" y1="286" x2="520" y2="286" stroke="#efe9ff" stroke-width="2"/>';
    h += '<rect x="472" y="317" width="76" height="7" rx="3.5" fill="#8e86ad"/>';
    for (var r = 478; r <= 544; r += 8) h += '<circle class="fl-roller" cx="' + r + '" cy="320.5" r="2.2" fill="#d9d4e8"/>';
    h += '<line x1="482" y1="324" x2="482" y2="386" stroke="#8e86ad" stroke-width="3"/><line x1="540" y1="324" x2="540" y2="386" stroke="#8e86ad" stroke-width="3"/>';
    /* the truck at the dock */
    h += '<g class="fl-truck"><g class="fl-truck-body">' +
      '<rect x="548" y="262" width="100" height="112" rx="9" fill="#fff" stroke="#ecdfd2" stroke-width="2"/>' +
      '<rect x="548" y="330" width="100" height="8" fill="#ff7a59"/>' +
      '<rect x="590" y="282" width="26" height="26" rx="8" fill="#ff7a59"/><path d="M597 293 L603 289 L609 293 L609 301 L597 301 Z" fill="#fff"/>' +
      '<rect x="549" y="268" width="11" height="100" rx="3" fill="#3b3550"/>' +
      '<rect class="fl-truck-door" x="549" y="268" width="11" height="100" rx="3" fill="#ffd2ad"/>' +
      '<rect x="646" y="300" width="32" height="74" rx="9" fill="#6fa8ff"/><rect x="652" y="308" width="19" height="18" rx="5" fill="#e8f4ff"/>' +
      '<circle cx="674" cy="358" r="3.2" fill="#ffe08a"/><rect x="548" y="370" width="130" height="7" rx="3.5" fill="#3b3550"/></g>' +
      '<g class="fl-wheel"><circle cx="574" cy="378" r="11" fill="#2e2a3f"/><circle cx="574" cy="378" r="4" fill="#d9d4e8"/></g>' +
      '<g class="fl-wheel"><circle cx="622" cy="378" r="11" fill="#2e2a3f"/><circle cx="622" cy="378" r="4" fill="#d9d4e8"/></g>' +
      '<g class="fl-wheel"><circle cx="662" cy="378" r="11" fill="#2e2a3f"/><circle cx="662" cy="378" r="4" fill="#d9d4e8"/></g></g>';
    h += '<g class="fl-pickers"></g><g class="fl-fx"></g></svg>';
    return h;
  }

  /* ------------------------------------------------------------------ the little world */
  var A = {
    root: null, svg: null, raf: 0, last: 0, running: false, built: false,
    inView: false, userPaused: false, reduced: false, frames: 0, skip: false,
    pickers: [], slots: [], table: [], parcels: [], hops: [], fx: [],
    packQueue: 0, packBusy: 0, truck: null, clockMin: 420, dockBusy: null
  };

  function el(name, attrs) {
    var e = doc.createElementNS(NS, name);
    for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) e.setAttribute(k, attrs[k]);
    return e;
  }
  function boxEl(w, h, c) {
    var g = el("g", {});
    g.appendChild(el("rect", { x: -w / 2, y: -h, width: w, height: h, rx: 3, fill: c }));
    g.appendChild(el("rect", { x: -2, y: -h, width: 4, height: h, fill: "#fff", opacity: ".5" }));
    return g;
  }

  function build() {
    A.root = doc.getElementById("hero-art");
    if (!A.root || A.built) return;
    A.root.innerHTML = sceneMarkup();
    A.svg = A.root.querySelector("svg");
    A.built = true;
    var q = function (s) { return A.svg.querySelector(s); };
    A.hourHand = q(".fl-hand-h");
    A.minHand = q(".fl-hand-m");
    A.tableG = q(".fl-table");
    A.fxG = q(".fl-fx");
    A.packerArms = q(".fl-packer");
    A.slots = Array.prototype.map.call(A.svg.querySelectorAll(".fl-slot"), function (g) {
      var u = +g.getAttribute("data-u"), l = +g.getAttribute("data-l"), k = +g.getAttribute("data-k");
      var r = g.querySelector("rect");
      return { g: g, u: u, x: SHELF_X[u] + SLOT_DX[k] + 8, y: BOARD_Y[l], h: +r.getAttribute("height"), c: r.getAttribute("fill"),
        full: true, back: 0 };
    });
    var looks = [
      ["#5cc8a1", "#f2c29b", "#4a2f23", "#ff7a59"],
      ["#6fa8ff", "#c68642", "#1f1a17", "#2fbf86"],
      ["#ffc94d", "#8d5524", "#2b2b2b", "#4f8cff"]
    ];
    var pg = q(".fl-pickers");
    var html = "";
    /* one picker with a cart (the floor also simulates carts), two forklifts */
    var lifts = [["#ffc94d", "#ff7a59"], ["#6fa8ff", "#ffc94d"]];
    looks.forEach(function (lk, i) {
      html += i === 0 ? pickerMarkup(i, lk[0], lk[1], lk[2], lk[3]) : liftMarkup(i, lifts[i - 1][0], lifts[i - 1][1], lk[1]);
    });
    /* the markup is parsed in the SVG namespace by going through a throwaway svg */
    var tmp = doc.createElementNS(NS, "svg");
    tmp.innerHTML = html;
    /* the picker by the first unit; the forklifts start clear of every unit's loading place (one at the left end,
     * one on the way to the dock), so a waiting forklift never stands in front of a unit the other one is working */
    var starts = [150, 64, 440];
    var nodes = Array.prototype.slice.call(tmp.childNodes);
    nodes.forEach(function (node, i) {
      pg.appendChild(node);
      var p = { g: node, flip: node.querySelector(".fl-flip"), lane: LANES[i], x: starts[i], dir: i === 1 ? -1 : 1, home: i,
        speed: rnd(44, 54), load: 0, cap: 2 + (i % 2), phase: "wait", timer: 0.4 + i * 0.9, target: 0, slot: null,
        loads: Array.prototype.slice.call(node.querySelectorAll(".fl-ld")) };
      if (i > 0) {
        p.kind = "lift";
        p.speed = rnd(66, 76);
        p.timer = i === 1 ? 0.5 : 3.4;
        p.car = node.querySelector(".fl-car");
        p.c = 0;
        p.wang = 0;
        p.slots = [];
        p.whl = Array.prototype.map.call(node.querySelectorAll(".fl-whl"), function (w) {
          return { el: w, cx: +w.getAttribute("data-cx"), cy: +w.getAttribute("data-cy"), k: 8.5 / +w.getAttribute("data-r") };
        });
        p.loads = Array.prototype.slice.call(node.querySelectorAll(".fl-ld"));
      }
      A.pickers.push(p);
      place(p);
    });
    A.truck = { g: q(".fl-truck"), door: q(".fl-truck-door"), wheels: Array.prototype.slice.call(A.svg.querySelectorAll(".fl-wheel")),
      x: 0, state: "home", t: 0, load: 0, doorK: 0 };
    setDoor(0);
    fitView();
  }

  function place(p) {
    p.g.setAttribute("transform", "translate(" + f1(p.x) + " " + p.lane.y + ") scale(" + p.lane.s + ")");
    p.flip.setAttribute("transform", p.dir < 0 ? "scale(-1 1)" : "");
  }
  function setWalking(p, on) {
    if (on) p.g.classList.add("walking"); else p.g.classList.remove("walking");
  }
  function basketAt(p) { return { x: p.x + p.dir * 31 * p.lane.s, y: p.lane.y - 31 * p.lane.s }; }
  function nextShelf(p) {
    var full = A.slots.filter(function (s) { return s.full && !s.claimed; });
    if (!full.length) return null;
    /* each picker mostly works one unit, so the three spread over the aisle */
    var own = full.filter(function (s) { return s.u === p.home; });
    var pool = (own.length && Math.random() < 0.75) ? own : full;
    var s = pool[Math.floor(Math.random() * pool.length)];
    s.claimed = true;
    return s;
  }
  function goTo(p, x, then) {
    p.target = x;
    p.after = then;
    p.dir = x >= p.x ? 1 : -1;
    p.phase = "walk";
    setWalking(p, true);
  }
  function startPick(p) {
    var s = nextShelf(p);
    if (!s) { p.phase = "wait"; p.timer = 1; return; }
    p.slot = s;
    goTo(p, s.x, "pick");
  }

  /* ---- a forklift: take a pallet from a shelf, carry it to the truck, lift it in, go back ---- */
  function liftSpin(p, dx) {
    p.wang += dx * p.dir * 57.3;
    for (var k = 0; k < p.whl.length; k++) {
      var w = p.whl[k];
      w.el.setAttribute("transform", "rotate(" + f1((p.wang * w.k) % 360) + " " + w.cx + " " + w.cy + ")");
    }
  }
  /* the forks ride to a height (px per second); true when they are there */
  function liftTo(p, to, dt, rate) {
    var d = to - p.c, st = rate * dt;
    if (Math.abs(d) <= st) p.c = to; else p.c += st * (d > 0 ? 1 : -1);
    p.car.setAttribute("transform", "translate(0 " + f1(p.c) + ")");
    return p.c === to;
  }
  /* the other forklift (there are two) */
  function otherLift(p) {
    for (var i = 0; i < A.pickers.length; i++) if (A.pickers[i] !== p && A.pickers[i].kind === "lift") return A.pickers[i];
    return null;
  }
  function liftStart(p) {
    /* never the unit the other forklift works at: two forklifts at one unit read as one tangle */
    var o = otherLift(p), busy = (o && o.unit !== null && o.unit !== undefined) ? o.unit : -1;
    var full = A.slots.filter(function (s) { return s.full && !s.claimed && s.u !== busy; });
    if (!full.length) { p.phase = "wait"; p.timer = 1; return; }
    var own = full.filter(function (s) { return s.u === p.home; });
    var u = (own.length && Math.random() < 0.6) ? p.home : full[Math.floor(Math.random() * full.length)].u;
    p.unit = u;
    p.slots = full.filter(function (s) { return s.u === u; }).slice(0, 3);
    p.slots.forEach(function (s) { s.claimed = true; });
    /* the pallet (55 across the forklift's drawing) is brought to the middle of the unit; the forklift comes from the
     * side away from the other forklift's unit, so their pallets never meet, and faces the unit once it is there */
    var centre = SHELF_X[u] + 38, s0 = p.lane.s;
    p.face = (busy >= 0) ? (busy < u ? -1 : 1) : (p.x <= centre ? 1 : -1);
    p.target = centre - p.face * 55 * s0;
    p.dir = p.target >= p.x ? 1 : -1;
    p.after = "raise";
    p.phase = "walk";
    setWalking(p, true);
  }
  function stepLift(p, dt) {
    var s = p.lane.s, d, st, m, n, u, nx;
    if (p.phase === "wait") {
      p.timer -= dt;
      if (p.timer <= 0) liftStart(p);
      return;
    }
    if (p.phase === "walk") {
      d = p.target - p.x;
      st = p.speed * dt;
      /* a gap behind the other forklift when both drive the same way, or when it is at the dock: they never drive
       * through each other */
      var o = otherLift(p);
      if (o && d !== 0) {
        var way = d > 0 ? 1 : -1, ahead = (o.x - p.x) * way;
        /* at the dock the gap always holds (the dock place itself is just short of a forklift unloading there);
         * on the way it holds behind one driving the same way that this one would otherwise catch up with */
        var atDock = o.x >= DOCK_STOP - 40;
        var sameWay = o.phase === "walk" && o.target !== o.x && (o.target - o.x) * way > 0;
        if (ahead > 0 && ahead < LIFT_GAP + st && (atDock || (sameWay && Math.abs(d) > ahead - 1))) {
          place(p);
          return;
        }
      }
      if (Math.abs(d) <= st) {
        liftSpin(p, d);
        p.x = p.target;
        setWalking(p, false);
        p.phase = p.after;
        p.timer = 0;
        p.did = 0;
        if (p.face) { p.dir = p.face; p.face = 0; }
      } else {
        m = st * (d > 0 ? 1 : -1);
        p.x += m;
        liftSpin(p, m);
      }
      place(p);
      return;
    }
    p.timer += dt;
    if (p.phase === "raise") {
      if (liftTo(p, -24, dt, 70)) { p.phase = "load"; p.timer = 0; p.did = 0; }
      return;
    }
    if (p.phase === "load") {
      while (p.did < p.slots.length && p.timer > 0.1 + p.did * 0.28) {
        n = p.did;
        var sl = p.slots[n];
        sl.full = false;
        sl.g.setAttribute("opacity", "0");
        sl.back = rnd(5, 9);
        hop({ x: sl.x, y: sl.y }, { x: p.x + p.dir * LIFT_BOX[n].x * s, y: p.lane.y + (LIFT_BOX[n].y + p.c) * s },
          sl.c, 12 * s, 11 * s, 0.55, (function (pp, nn, ss) {
            return function () { if (pp.loads[nn]) pp.loads[nn].setAttribute("opacity", "1"); ss.claimed = false; };
          })(p, n, sl));
        p.did += 1;
      }
      if (p.did >= p.slots.length && p.timer > 0.1 + p.slots.length * 0.28 + 0.65) { p.load = p.slots.length; p.phase = "lower"; p.timer = 0; }
      return;
    }
    if (p.phase === "lower") {
      if (liftTo(p, -8, dt, 60)) {
        /* carry the pallet to the truck; while the other forklift is at the dock, wait here at the unit (a queue spot
         * on the way would sit in another unit's loading place) */
        p.dir = 1;
        var wait = A.dockBusy && A.dockBusy !== p;
        p.target = wait ? p.x : DOCK_STOP;
        if (!wait) p.unit = null;
        p.after = "dockwait";
        p.phase = "walk";
        setWalking(p, !wait);
      }
      return;
    }
    if (p.phase === "dockwait") {
      /* the truck is in: lift the pallet to its floor height; when the truck is away, wait */
      if (A.truck.state === "home" && (!A.dockBusy || A.dockBusy === p)) {
        if (p.x < DOCK_STOP - 1) {
          p.unit = null;
          p.target = DOCK_STOP; p.after = "dockwait"; p.phase = "walk"; setWalking(p, true);
          return;
        }
        A.dockBusy = p;
        p.phase = "dockraise";
        p.timer = 0;
      }
      return;
    }
    if (p.phase === "dockraise") {
      if (liftTo(p, -42, dt, 70)) { p.phase = "creep"; p.timer = 0; p.cx0 = p.x; }
      return;
    }
    if (p.phase === "creep") {
      u = Math.min(1, p.timer / 0.4);
      nx = p.cx0 + p.dir * 12 * u;
      liftSpin(p, nx - p.x);
      p.x = nx;
      place(p);
      if (u >= 1) { p.phase = "release"; p.timer = 0; p.did = 0; }
      return;
    }
    if (p.phase === "release") {
      while (p.did < p.load && p.timer > 0.08 + p.did * 0.22) {
        n = p.did;
        if (p.loads[n]) p.loads[n].setAttribute("opacity", "0");
        hop({ x: p.x + p.dir * LIFT_BOX[n].x * s, y: p.lane.y + (LIFT_BOX[n].y + p.c) * s },
          { x: TRUCK_IN.x + 2 + n * 11, y: TRUCK_IN.y + 18 - n * 5 }, BOX[(n * 2 + p.home) % BOX.length], 12, 11, 0.45, function () {
            A.truck.load += 1;
            popMark(TRUCK_IN.x + 18, TRUCK_IN.y - 46);
            if (A.truck.load >= 4 && A.truck.state === "home") { A.truck.state = "closing"; A.truck.t = 0; }
          });
        p.did += 1;
      }
      if (p.did >= p.load && p.timer > 0.08 + p.load * 0.22 + 0.5) { p.load = 0; p.phase = "dockback"; p.timer = 0; p.cx0 = p.x; }
      return;
    }
    if (p.phase === "dockback") {
      u = Math.min(1, p.timer / 0.4);
      nx = p.cx0 - p.dir * 12 * u;
      liftSpin(p, nx - p.x);
      p.x = nx;
      place(p);
      var down = liftTo(p, 0, dt, 70);
      if (u >= 1 && down) { p.phase = "wait"; p.timer = rnd(0.2, 0.6); if (A.dockBusy === p) A.dockBusy = null; }
    }
  }

  /* a box flies on a small arc and lands with a squash */
  function hop(from, to, c, w, h, dur, done) {
    var g = boxEl(w, h, c);
    A.fxG.appendChild(g);
    A.hops.push({ g: g, from: from, to: to, t: 0, dur: dur, done: done, peak: Math.min(from.y, to.y) - 34 });
  }
  function stepHops(dt) {
    for (var i = A.hops.length - 1; i >= 0; i--) {
      var o = A.hops[i];
      o.t += dt;
      var k = Math.min(1, o.t / o.dur);
      var x = o.from.x + (o.to.x - o.from.x) * k;
      var y0 = o.from.y + (o.to.y - o.from.y) * k;
      /* a parabola through the peak */
      var mid = (o.from.y + o.to.y) / 2;
      var y = y0 - 4 * (mid - o.peak) * k * (1 - k);
      o.g.setAttribute("transform", "translate(" + f1(x) + " " + f1(y) + ")");
      if (k >= 1) {
        o.g.remove();
        A.hops.splice(i, 1);
        if (o.done) o.done();
      }
    }
  }
  /* a little mark that pops and floats away (a check when a parcel is on the truck) */
  function popMark(x, y) {
    var g = el("g", { "class": "fl-pop", transform: "translate(" + x + " " + y + ")" });
    g.appendChild(el("circle", { cx: 0, cy: 0, r: 9, fill: "#2fbf86" }));
    g.appendChild(el("path", { d: "M-4.2 0.4 L-1.2 3.4 L4.6 -3.2", fill: "none", stroke: "#fff", "stroke-width": 2.4,
      "stroke-linecap": "round", "stroke-linejoin": "round" }));
    var inner = el("g", { "class": "fl-pop-in" });
    while (g.firstChild) inner.appendChild(g.firstChild);
    g.appendChild(inner);
    A.fxG.appendChild(g);
    A.fx.push({ g: g, t: 0, dur: 1.4 });
  }
  function stepFx(dt) {
    for (var i = A.fx.length - 1; i >= 0; i--) {
      var o = A.fx[i];
      o.t += dt;
      if (o.t >= o.dur) { o.g.remove(); A.fx.splice(i, 1); }
    }
  }

  function stepPicker(p, dt) {
    if (p.phase === "wait") {
      p.timer -= dt;
      if (p.timer <= 0) startPick(p);
      return;
    }
    if (p.phase === "walk") {
      var d = p.target - p.x;
      var stepX = p.speed * dt;
      if (Math.abs(d) <= stepX) {
        p.x = p.target;
        setWalking(p, false);
        p.phase = p.after;
        p.timer = 0;
        p.did = 0;
      } else {
        p.x += stepX * (d > 0 ? 1 : -1);
      }
      place(p);
      return;
    }
    p.timer += dt;
    if (p.phase === "pick") {
      if (!p.did && p.timer > 0.28) {
        p.did = 1;
        p.g.classList.add("picking");
        var s = p.slot;
        s.full = false;
        s.g.setAttribute("opacity", "0");
        s.back = rnd(5, 9);
        var dest = basketAt(p);
        var n = p.load;
        hop({ x: s.x, y: s.y }, { x: dest.x, y: dest.y - 4 }, s.c, 13 * p.lane.s, 11 * p.lane.s, 0.55, function () {
          if (p.loads[n]) p.loads[n].setAttribute("opacity", "1");
        });
        p.load += 1;
      }
      if (p.timer > 0.9) {
        p.g.classList.remove("picking");
        p.slot.claimed = false;
        p.slot = null;
        if (p.load >= p.cap) goTo(p, PACK_STOP - (p.lane.s < 0.9 ? 18 : p.lane.s < 1 ? 9 : 0), "drop");
        else startPick(p);
      }
      return;
    }
    if (p.phase === "drop") {
      var gap = 0.2;
      while (p.did < p.load && p.timer > 0.15 + p.did * gap) {
        var i = p.load - 1 - p.did;
        var from = basketAt(p);
        if (p.loads[i]) p.loads[i].setAttribute("opacity", "0");
        var spot = TABLE_SPOTS[A.table.length % TABLE_SPOTS.length];
        hop({ x: from.x, y: from.y - 4 }, { x: spot + 6, y: 317 }, BOX[(i * 2 + p.lane.y) % BOX.length], 11, 10, 0.5, addToTable);
        p.did += 1;
      }
      if (p.did >= p.load && p.timer > 0.4 + p.load * gap) {
        A.packQueue += 1;
        p.load = 0;
        p.dir = -1;
        place(p);
        p.phase = "wait";
        p.timer = rnd(0.2, 0.7);
      }
    }
  }
  function addToTable() {
    if (A.table.length >= 3) return;
    var spot = TABLE_SPOTS[A.table.length];
    var g = boxEl(11, 10, BOX[(A.table.length * 3 + 1) % BOX.length]);
    g.setAttribute("transform", "translate(" + (spot + 6) + " 317)");
    A.tableG.appendChild(g);
    A.table.push(g);
  }
  function stepPacker(dt) {
    if (A.packBusy > 0) {
      A.packBusy -= dt;
      if (A.packBusy <= 0) {
        A.packerArms.classList.remove("packing");
        A.table.forEach(function (g) { g.remove(); });
        A.table = [];
        var g = boxEl(18, 15, "#e0a96d");
        g.setAttribute("class", "fl-parcel");
        A.fxG.appendChild(g);
        g.setAttribute("transform", "translate(446 317)");
        A.parcels.push({ g: g, x: 446 });
      }
      return;
    }
    if (A.packQueue > 0 && A.table.length) {
      A.packQueue -= 1;
      A.packBusy = 0.9;
      A.packerArms.classList.add("packing");
    } else if (A.packQueue > 0) {
      A.packQueue = 0;
    }
  }
  function stepParcels(dt) {
    var head = A.parcels[0];
    if (head && head.x >= CONVEYOR_END && A.truck.state === "home") {
      A.parcels.shift();
      head.g.remove();
      hop({ x: head.x, y: 317 }, { x: TRUCK_IN.x, y: TRUCK_IN.y }, "#e0a96d", 16, 13, 0.5, function () {
        A.truck.load += 1;
        popMark(TRUCK_IN.x + 18, TRUCK_IN.y - 46);
        if (A.truck.load >= 4 && A.truck.state === "home") { A.truck.state = "closing"; A.truck.t = 0; }
      });
    }
    A.parcels.forEach(function (o, i) {
      o.x = Math.min(CONVEYOR_END - i * 21, o.x + 62 * dt);
      o.g.setAttribute("transform", "translate(" + f1(o.x) + " 317)");
    });
  }
  function setDoor(k) {
    A.truck.doorK = k;
    A.truck.door.setAttribute("transform", "translate(0 " + f1(268 * (1 - k)) + ") scale(1 " + Math.max(0.001, k) + ")");
  }
  function stepTruck(dt) {
    var T = A.truck;
    T.t += dt;
    if (T.state === "closing") {
      setDoor(Math.min(1, T.t / 0.5));
      if (T.t >= 0.6) { T.state = "leaving"; T.t = 0; }
    } else if (T.state === "leaving") {
      var k = Math.min(1, T.t / 1.6);
      T.x = 190 * k * k;
      if (T.t > 0.1 && T.t < 1.2 && Math.random() < dt * 9) puff(546 + T.x, 366);
      if (k >= 1) { T.state = "away"; T.t = 0; }
    } else if (T.state === "away") {
      if (T.t >= 1.4) { T.state = "back"; T.t = 0; T.load = 0; }
    } else if (T.state === "back") {
      var b = Math.min(1, T.t / 1.7);
      T.x = 190 * (1 - easeOutBack(b));
      if (b >= 1) { T.x = 0; T.state = "opening"; T.t = 0; }
    } else if (T.state === "opening") {
      setDoor(Math.max(0, 1 - T.t / 0.5));
      if (T.t >= 0.5) { T.state = "home"; T.t = 0; setDoor(0); }
    }
    var bounce = (T.state === "leaving" || T.state === "back") ? Math.sin(T.t * 22) * 0.9 : 0;
    T.g.setAttribute("transform", "translate(" + f1(T.x) + " " + f1(bounce) + ")");
  }
  function puff(x, y) {
    var c = el("circle", { cx: x, cy: y, r: 5, fill: "#e9e4f5", "class": "fl-puff" });
    A.fxG.appendChild(c);
    A.fx.push({ g: c, t: 0, dur: 0.9 });
  }
  function stepShelves(dt) {
    A.slots.forEach(function (s) {
      if (s.full || s.claimed) return;
      s.back -= dt;
      if (s.back <= 0) {
        s.full = true;
        s.g.setAttribute("opacity", "1");
        /* the pop plays through the Web Animations API: restarting a CSS animation would need a layout read here,
         * inside the frame loop */
        if (typeof s.g.animate === "function") {
          s.g.animate([{ transform: "scale(0.2)" }, { transform: "scale(1)" }],
            { duration: 550, easing: "cubic-bezier(0.34, 1.56, 0.64, 1)" });
        }
      }
    });
  }
  /* the clock shows the live day's time when it is playing, else a day of its own */
  function stepClock(dt) {
    var H = global.FloorHero;
    var m = null;
    if (H && H.ctls && H.ctls.length && typeof H.t === "number") m = (H.clock0 || 0) + H.t;
    if (m === null) { A.clockMin += dt * 5; m = A.clockMin; }
    var hr = ((m / 60) % 12) * 30, mn = (m % 60) * 6;
    A.hourHand.setAttribute("transform", "rotate(" + f1(hr) + " 84 190)");
    A.minHand.setAttribute("transform", "rotate(" + f1(mn) + " 84 190)");
  }

  function tick(ts) {
    if (!A.running) return;
    A.raf = global.requestAnimationFrame(tick);
    if (!A.last) { A.last = ts; return; }
    var dt = Math.min(0.05, (ts - A.last) / 1000);
    /* a machine that already slowed the live day down draws this at half the frames */
    var H = global.FloorHero;
    A.skip = !!(H && H.level >= 2);
    A.frames += 1;
    if (A.skip && (A.frames % 2)) return;
    if (A.skip) dt = Math.min(0.1, (ts - A.last) / 1000);
    A.last = ts;
    A.pickers.forEach(function (p) { if (p.kind === "lift") stepLift(p, dt); else stepPicker(p, dt); });
    stepHops(dt);
    stepFx(dt);
    stepPacker(dt);
    stepParcels(dt);
    stepTruck(dt);
    stepShelves(dt);
    stepClock(dt);
  }

  /* ------------------------------------------------------------------ when it may move */
  function shouldRun() { return A.built && A.inView && !A.userPaused && !A.reduced && !doc.hidden; }
  function sync() {
    var go = shouldRun();
    if (A.svg) A.svg.classList.toggle("is-paused", !go);
    if (go && !A.running) {
      A.running = true;
      A.last = 0;
      A.raf = global.requestAnimationFrame(tick);
    } else if (!go && A.running) {
      A.running = false;
      if (A.raf) global.cancelAnimationFrame(A.raf);
      A.raf = 0;
    }
  }
  function fitView() {
    if (!A.svg) return;
    var band = global.matchMedia && global.matchMedia(BAND_MQ).matches;
    A.svg.setAttribute("viewBox", band ? VIEW_BAND : VIEW_WIDE);
    A.svg.setAttribute("preserveAspectRatio", band ? "xMidYMid slice" : "xMidYMid meet");
  }
  function still() {
    /* with less motion: one calm picture, a picker at a shelf and one by the packing table */
    if (!A.built) return;
    stepClock(0);
    if (A.reduced) {
      /* a forklift with a pallet of boxes on raised forks, another waiting empty beside it */
      var fl = A.pickers.filter(function (p) { return p.kind === "lift"; });
      if (fl[0]) {
        fl[0].c = -16;
        fl[0].car.setAttribute("transform", "translate(0 -16)");
        fl[0].loads.forEach(function (b) { b.setAttribute("opacity", "1"); });
        fl[0].load = 3;
      }
    }
  }

  function init() {
    build();
    if (!A.built) return;
    var mq = global.matchMedia ? global.matchMedia("(prefers-reduced-motion: reduce)") : null;
    A.reduced = !!(mq && mq.matches);
    if (mq && mq.addEventListener) mq.addEventListener("change", function (e) { A.reduced = e.matches; sync(); });
    var wide = global.matchMedia ? global.matchMedia(BAND_MQ) : null;
    if (wide && wide.addEventListener) wide.addEventListener("change", fitView);
    if ("IntersectionObserver" in global) {
      var io = new global.IntersectionObserver(function (entries) {
        entries.forEach(function (e) { A.inView = e.isIntersecting; });
        sync();
      }, { threshold: 0 });
      io.observe(A.root);
    } else {
      A.inView = true;
    }
    doc.addEventListener("visibilitychange", sync);
    still();
    sync();
  }

  global.FloorHeroArt = {
    setPaused: function (on) { A.userPaused = !!on; sync(); },
    stats: function () {
      return { built: A.built, running: A.running, inView: A.inView, reduced: A.reduced, paused: A.userPaused,
        frames: A.frames, pickers: A.pickers.map(function (p) { return Math.round(p.x); }), truck: A.truck ? A.truck.state : null,
        lifts: A.pickers.filter(function (p) { return p.kind === "lift"; }).map(function (p) {
          return { x: Math.round(p.x), forks: Math.round(p.c), load: p.load, phase: p.phase };
        }) };
    }
  };
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", init); else init();
})(window);
