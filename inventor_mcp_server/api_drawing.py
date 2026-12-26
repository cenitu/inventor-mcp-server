"""Working in an open drawing: orthographic views (Base View) and general dimensions."""
if __package__:
    from .api_common import *  # noqa: F401,F403
else:  # server.py run as a script: the modules sit on sys.path
    from api_common import *  # noqa: F401,F403


class DrawingMixin:
    # ---------- Orthographic views ----------

    _BASE_VIEWS = {"front": 10764, "top": 10754, "right": 10755, "left": 10758, "back": 10756, "bottom": 10757}
    # Which model axes are (width, height, depth) of each base view
    _VIEW_AXES = {"front": (0, 1, 2), "back": (0, 1, 2), "top": (0, 2, 1), "bottom": (0, 2, 1),
                  "right": (2, 1, 0), "left": (2, 1, 0)}
    # Where a projected view goes in third angle projection (ANSI); first angle (ISO) mirrors it
    _SIDES = {"top": (0, 1), "bottom": (0, -1), "right": (1, 0), "left": (-1, 0)}
    _VIEW_GAP = 2.5  # cm between views: room for dimensions

    def add_drawing_views(self, model_path: str = "", views: str = "top,right", base: str = "front",
                          scale: float = 0, position=None, hidden_lines: bool = False,
                          template: str = "ISO") -> str:
        """Base View command: a base view of a model and views projected from it, in the
        active drawing (a new one from `template` if the active document is no drawing).
        The drawing stays open. position: centre of the base view, [x, y] mm from the
        sheet's bottom left."""
        base = base.strip().lower()
        if base not in self._BASE_VIEWS:
            raise ValueError(f"base must be one of {', '.join(self._BASE_VIEWS)}")
        names = list(dict.fromkeys(v.strip().lower() for v in views.split(",") if v.strip()))
        unknown = [n for n in names if n not in self._SIDES and n != "iso"]
        if unknown:
            raise ValueError(f"Projected views can be {', '.join(self._SIDES)}, iso — not {', '.join(unknown)}")
        if position is not None and len(position) != 2:
            raise ValueError("position is [x, y] in mm on the sheet")
        active = self.app.ActiveDocument
        is_drawing = active is not None and active.DocumentType == kDrawingDocumentObject
        model = self._drawing_model(model_path, active, is_drawing)
        rb = model.ComponentDefinition.RangeBox
        extent = [rb.MaxPoint.X - rb.MinPoint.X, rb.MaxPoint.Y - rb.MinPoint.Y, rb.MaxPoint.Z - rb.MinPoint.Z]
        w, h, d = (max(extent[i], 1e-6) for i in self._VIEW_AXES[base])

        drawing = active if is_drawing else self.app.Documents.Add(
            kDrawingDocumentObject, self._drawing_template(template), True)
        try:
            drawing.Activate()
            sheet = drawing.ActiveSheet
            first_angle = bool(drawing.StylesManager.ActiveStandardStyle.FirstAngleProjection)
            turn = -1 if first_angle else 1
            sides = {n: (self._SIDES[n][0] * turn, self._SIDES[n][1] * turn) for n in names if n != "iso"}
            used = set(sides.values())
            left, right, below, above = ((s in used) for s in ((-1, 0), (1, 0), (0, -1), (0, 1)))
            if "iso" in names:  # up and to the right of the base view
                right, above = True, True
            if not scale:
                fit = min((sheet.Width * 0.85 - (left + right) * self._VIEW_GAP) / (w + (left + right) * d),
                          (sheet.Height * 0.70 - (below + above) * self._VIEW_GAP) / (h + (below + above) * d))
                scale = next((s for s in self._SCALES if s <= fit), self._SCALES[-1])
            reach = d * scale + self._VIEW_GAP  # what a neighbour adds to one side of the base view
            if position is None:  # the group centred on the sheet, above the title block
                cx = sheet.Width * 0.5 + (left - right) * reach / 2
                cy = sheet.Height * 0.60 + (below - above) * reach / 2
            else:
                cx, cy = position[0] / 10, position[1] / 10
            tg = self._tg()
            style = 32257 if hidden_lines else 32258  # hidden lines shown / removed
            base_view = sheet.DrawingViews.AddBaseView(
                model, tg.CreatePoint2d(cx, cy), scale, self._BASE_VIEWS[base], style)
            placed = [self._view_line(base_view, f"base ({base})")]
            dx, dy = (w + d) * scale / 2 + self._VIEW_GAP, (h + d) * scale / 2 + self._VIEW_GAP
            for name in names:
                sx, sy = (1, 1) if name == "iso" else sides[name]
                point = tg.CreatePoint2d(cx + sx * dx, cy + sy * dy)
                self._annotate(placed, name, lambda: self._projected_view(sheet, base_view, point, name))
        except Exception:
            if not is_drawing:
                drawing.Close(True)
            raise
        ratio = f"{scale:g}:1" if scale >= 1 else f"1:{1 / scale:g}"
        return (f"{'Views added to' if is_drawing else 'New drawing'} {drawing.DisplayName}: "
                f"{model.DisplayName}, scale {ratio}, {'first' if first_angle else 'third'} angle projection, "
                f"sheet {sheet.Width * 10:.0f}x{sheet.Height * 10:.0f} mm\n" + "\n".join(placed))

    def _projected_view(self, sheet, base_view, point, name: str) -> str:
        iso = name == "iso"
        if not iso:
            view = sheet.DrawingViews.AddProjectedView(base_view, point, 32260)  # styled as the base view
        else:
            view = sheet.DrawingViews.AddProjectedView(base_view, point, 32259, base_view.Scale / 2)  # shaded
            # Not aligned with the base view, and its size is only known now: beyond the base
            # view's top right corner it is clear of the other views — but inside the border.
            x = max(view.Center.X, base_view.Left + base_view.Width + 0.5 + view.Width / 2)
            y = max(view.Center.Y, base_view.Top + 0.5 + view.Height / 2)
            x = min(x, sheet.Width - 1.5 - view.Width / 2)
            y = min(y, sheet.Height - 1.5 - view.Height / 2)
            view.Position = self._tg().CreatePoint2d(x, y)
        return self._view_line(view, name)

    def _drawing_model(self, model_path: str, active, is_drawing: bool):
        """The part or assembly to draw: the given file, the active model, or the one the
        active drawing already shows."""
        if model_path:
            path = os.path.abspath(model_path)
            if not os.path.isfile(path):
                raise ValueError(f"No such model: {path}")
            model = self.app.Documents.Open(path, False)
        elif is_drawing:
            refs = active.ReferencedDocuments
            if refs.Count != 1:
                raise ValueError(f"The drawing references {refs.Count} models — name one with model_path")
            model = refs.Item(1)
        else:
            model = self.active_document()
        if model.DocumentType not in (kPartDocumentObject, kAssemblyDocumentObject):
            raise ValueError("Views are made of a part or an assembly")
        if not model.FullFileName:
            raise RuntimeError("Save the model first — a drawing references the file.")
        return model

    @staticmethod
    def _view_line(view, what: str) -> str:
        return (f"{view.Name} — {what}: centre ({view.Center.X * 10:.1f}, {view.Center.Y * 10:.1f}), "
                f"size {view.Width * 10:.1f} x {view.Height * 10:.1f} mm")

    # ---------- The geometry of a view ----------

    _CURVE_NAMES = {5123: "line", 5124: "circle", 5125: "arc", 5126: "ellipse", 5127: "elliptical arc",
                    5128: "spline", 5129: "polyline"}

    def _sheet(self):
        doc = self.active_document()
        if doc.DocumentType != kDrawingDocumentObject:
            raise RuntimeError("The active document is not a drawing")
        return doc.ActiveSheet

    @staticmethod
    def _drawing_view(sheet, view: str):
        """A view of the sheet by name or number; "" = the first one (the base view)."""
        all_views = [sheet.DrawingViews.Item(i) for i in range(1, sheet.DrawingViews.Count + 1)]
        if not all_views:
            raise RuntimeError("The sheet has no views — add_drawing_views makes them")
        key = str(view).strip()
        if not key:
            return all_views[0]
        for i, v in enumerate(all_views, 1):
            if key.lower() == v.Name.lower() or key == str(i):
                return v
        raise ValueError(f"No view {key!r} — the sheet has {', '.join(v.Name for v in all_views)}")

    def view_curves(self, view: str = "") -> str:
        """The curves of a drawing view, numbered for add_dimension. Positions in sheet mm,
        lengths and diameters in model mm."""
        v = self._drawing_view(self._sheet(), view)
        at = lambda p: f"({p.X * 10:.2f}, {p.Y * 10:.2f})"
        out = []
        for i in range(1, v.DrawingCurves.Count + 1):
            c = v.DrawingCurves.Item(i)
            try:
                kind = c.CurveType
                text = f"{i}: {self._CURVE_NAMES.get(kind, kind)}"
                if kind == kLineSegmentCurve:
                    a, b = c.StartPoint, c.EndPoint
                    way = "horizontal " if abs(a.Y - b.Y) < 1e-4 else "vertical " if abs(a.X - b.X) < 1e-4 else ""
                    text = (f"{i}: {way}line {at(a)}-{at(b)}, "
                            f"length {math.hypot(b.X - a.X, b.Y - a.Y) / v.Scale * 10:g}")
                elif kind in (kCircleCurve, 5125):
                    radius = c.Segments.Item(1).Geometry.Radius
                    text += f" centre {at(c.CenterPoint)}, diameter {round(radius * 2 / v.Scale * 10, 3):g}"
                    if kind == 5125:
                        text += f", {at(c.StartPoint)}-{at(c.EndPoint)}"
                out.append(text)
            except Exception as e:
                out.append(f"{i}: unreadable ({describe_com_error(e)})")
        return (f"{v.Name}: {v.DrawingCurves.Count} curve(s), outline x {v.Left * 10:.1f}..{(v.Left + v.Width) * 10:.1f}, "
                f"y {(v.Top - v.Height) * 10:.1f}..{v.Top * 10:.1f} mm\n" + "\n".join(out))

    # ---------- General dimensions ----------

    _DIMENSIONS = ("auto", "horizontal", "vertical", "aligned", "radius", "diameter", "angular")
    _LINEAR_TYPES = {"aligned": 60161, "horizontal": 60162, "vertical": 60163}
    _POINTS = {"start": 57857, "end": 57858, "mid": 57859, "center": 57860, "left": 57861, "right": 57862,
               "top": 57863, "bottom": 57864}

    def add_dimension(self, curve1: int, curve2: int = 0, view: str = "", kind: str = "auto",
                      point1: str = "", point2: str = "", position=None, offset: float = 12) -> str:
        """Dimension command (general dimension) on curves of a drawing view, numbered as
        view_curves lists them. position: [x, y] of the text in sheet mm; without it the
        text goes `offset` mm outside the view."""
        kind = kind.strip().lower()
        if kind not in self._DIMENSIONS:
            raise ValueError(f"kind must be one of {', '.join(self._DIMENSIONS)}")
        points = [p.strip().lower() for p in (point1, point2)]
        for p in points:
            if p and p not in self._POINTS:
                raise ValueError(f"A point of a curve is one of {', '.join(self._POINTS)} — not {p!r}")
        if kind in ("radius", "diameter") and curve2:
            raise ValueError(f"A {kind} dimension takes one curve")
        if kind == "angular" and not curve2:
            raise ValueError("An angular dimension takes two lines")
        if position is not None and len(position) != 2:
            raise ValueError("position is [x, y] in mm on the sheet")
        sheet = self._sheet()
        v = self._drawing_view(sheet, view)
        curves = []
        for number in (curve1, curve2) if curve2 else (curve1,):
            if not 1 <= number <= v.DrawingCurves.Count:
                raise ValueError(f"No curve {number} in {v.Name} — it has {v.DrawingCurves.Count}")
            curves.append(v.DrawingCurves.Item(number))
        types = [c.CurveType for c in curves]
        round_ones = (kCircleCurve, 5125)
        if kind == "auto":
            kind = self._dimension_kind(curves, types, points)
        if kind in ("radius", "diameter") and types[0] not in round_ones:
            raise ValueError(f"A {kind} dimension needs a circle or an arc")
        if (kind == "angular" or (len(curves) == 1 and kind in self._LINEAR_TYPES)) and \
                any(t != kLineSegmentCurve for t in types):
            raise ValueError(f"A {kind} dimension here needs straight lines")

        gd = sheet.DrawingDimensions.GeneralDimensions
        tg = self._tg()
        given = None if position is None else (position[0] / 10, position[1] / 10)
        gap = offset / 10

        def intent(curve, point=""):
            if point:
                return sheet.CreateGeometryIntent(curve, self._POINTS[point])
            return sheet.CreateGeometryIntent(curve)

        if kind in ("radius", "diameter"):
            c = curves[0]
            r = c.Segments.Item(1).Geometry.Radius + gap
            spot = given or (c.CenterPoint.X + r * 0.7071, c.CenterPoint.Y + r * 0.7071)
            add = gd.AddRadius if kind == "radius" else gd.AddDiameter
            dim = add(tg.CreatePoint2d(*spot), intent(c))
        elif kind == "angular":
            mids = [(c.MidPoint.X, c.MidPoint.Y) for c in curves]
            spot = given or ((mids[0][0] + mids[1][0]) / 2, (mids[0][1] + mids[1][1]) / 2)
            dim = gd.AddAngular(tg.CreatePoint2d(*spot), intent(curves[0]), intent(curves[1]))
        else:
            if len(curves) == 1:  # the length of one line: between its ends
                curves = curves * 2
                points = [points[0] or "start", points[1] or "end"]
            else:  # a circle or an arc is measured from its centre
                points = [p or ("center" if t in round_ones else "") for p, t in zip(points, types)]
            a, b = (self._anchor(c, p) for c, p in zip(curves, points))
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            if given:
                spot = given
            elif kind == "horizontal":
                spot = (mx, v.Top + gap)
            elif kind == "vertical":
                spot = (v.Left - gap, my)
            else:
                length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
                spot = (mx - (b[1] - a[1]) / length * gap, my + (b[0] - a[0]) / length * gap)
            dim = gd.AddLinear(tg.CreatePoint2d(*spot), intent(curves[0], points[0]),
                               intent(curves[1], points[1]), self._LINEAR_TYPES[kind])
        value = (f"{math.degrees(dim.ModelValue):g} deg" if kind == "angular"
                 else f"{round(dim.ModelValue * 10, 4):g} mm")
        return f"{kind} dimension on {v.Name}: {value}"

    @staticmethod
    def _anchor(curve, point: str) -> tuple:
        """About where a dimension takes hold of a curve (sheet cm) — only to place its text."""
        p = {"start": "StartPoint", "end": "EndPoint", "center": "CenterPoint"}.get(point, "MidPoint")
        got = getattr(curve, p) or curve.CenterPoint
        return got.X, got.Y

    def _dimension_kind(self, curves, types, points) -> str:
        """What the Dimension command would make of this selection."""
        def lies(c):
            a, b = c.StartPoint, c.EndPoint
            return math.atan2(b.Y - a.Y, b.X - a.X) % math.pi

        def way(angle):  # the dimension that measures across a line lying at this angle
            if min(angle, math.pi - angle) < 1e-4:
                return "vertical"
            return "horizontal" if abs(angle - math.pi / 2) < 1e-4 else ""

        if len(curves) == 1:
            if types[0] == kCircleCurve:
                return "diameter"
            if types[0] == 5125:
                return "radius"
            a = lies(curves[0])  # a line's own length runs along it, not across
            return {"vertical": "horizontal", "horizontal": "vertical", "": "aligned"}[way(a)]
        if all(t == kLineSegmentCurve for t in types) and not any(points):
            a, b = lies(curves[0]), lies(curves[1])
            if abs(math.sin(a - b)) > 1e-4:
                return "angular"
            return way(a) or "aligned"
        return "aligned"
