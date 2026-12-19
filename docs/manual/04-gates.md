# 4. Gates

The kinds of gates, how to draw and change them, how the tree is read, how gates are shared between the samples
of a group, and how gates are combined.

## 4.1 The gate tools

The tools are in the bar under the menus. Click a tool, then draw on the plot. The tool stays active for the
next gate; click it again or press Esc to leave it. After drawing, a box asks for the name of the gate.

| Tool | How to draw | |
|---|---|---|
| **Rectangle** | Drag. | |
| **Polygon** | Click the corners; double-click, or click the first corner, to finish. | Shift keeps an edge at a multiple of 45°. Esc cancels. |
| **Freehand** | Drag along the outline. | Becomes a polygon. |
| **Auto** | Click near the centre of a population. | A polygon that follows the density contour. |
| **Ellipse** | Drag. | Turn and reshape it afterwards with its handles. |
| **Quad** | Click where the four populations meet. | Four populations at once; the arms stay straight and at right angles. |
| **Spider** | Click where the four populations meet. | Like Quad, but each arm can be tilted with the handle at its end. |
| **Curly quad** | Click where the four populations meet. | The borders to the right and upwards are curves; for two fluorescence axes. |
| **Range** | Drag across a histogram. | Histograms only. |
| **Bisector** | Click on a histogram. | Splits it into a negative and a positive population. |

![A rectangle, an ellipse and a polygon on one plot](images/en/ch4-1-kinds.png)

## 4.2 Changing a gate

Click a gate to select it. Then:

- **Move** it by dragging, or with the arrow keys (one pixel; with Shift ten).
- **Reshape** it by dragging a handle.
- **Move its label** by dragging the label.
- **Delete** it with Delete or Backspace.
- **Edit ▸ Undo** (Ctrl+Z) takes back any of these.

Right-click a gate, on the plot or in the tree, for its menu:

![The menu of a gate](images/en/ch4-2-menu.png)

- **Open this population** shows the events inside the gate (the same as a double-click).
  **Open the plot this gate was drawn on** goes the other way: to the parent plot, with the gate selected.
- **Rename** and **Change colour…** — the colour is that of the gate's line, its label and its mark in the
  tree, and the same gate takes the same colour in the other samples.
- **Colour by population** shows the cells of the gate as coloured dots on other plots (chapter 3).
- The entries for the group are described in 4.4; dimensionality reduction and clustering in chapter 10, export
  in chapter 12.

**Active Gate** at the bottom opens a panel for the selected gate:

![The panel of the selected gate](images/en/ch4-3-active-gate.png)

It shows the name, the kind, the count and the frequencies of the parent and of all events. The limits of a
rectangle can be typed as numbers. The panel also adds statistics to the tree (chapter 7) and makes Boolean
gates (4.5).

## 4.3 Reading the tree

Under each sample, the list at the left shows the gates as a tree: a gate drawn inside another gate is indented
under it. Each row gives the percentage of the parent population and the number of events.

- Click a population to show its events in the plot. **▲ Parent** above the plot goes one level up.
- The triangle at the left of a row opens and closes what is below it; **Expand all** and **Collapse all** do
  that for every sample.
- With Ctrl+click and Shift+click several rows are selected; the right-click menu and Delete then act on all of
  them.

## 4.4 Gates in a group

A gate is drawn on one sample. To use it on the others:

- **Gate ▸ Apply to group** copies all gates of the sample on display to every sample of the group selected at
  the left. **Gate ▸ Apply to all samples** does the same regardless of group. Shapes that were changed on
  individual samples are replaced.
- In the right-click menu, **Copy this gate only to group** copies just that gate and the populations under it;
  the other gates of the other samples stay as they are.
- A population can also be dragged from the tree onto a group in the list.

After that the gate is the same gate in all those samples. Its name is shown in bold and in colour in the tree.

![One gate moved on one sample](images/en/ch4-4-per-sample.png)

If you now move the gate on one sample, only that sample changes, and the gate is marked **Own** there. This is
how a gate is adjusted for a sample whose populations lie a little differently. To give all samples the same
shape again, apply the gates to the group once more.

If the gates of a group must never differ, tick **Sync** in the row of the group: every change of a gate is
then made on all its samples at once.

## 4.5 Boolean gates

A Boolean gate is defined by other gates instead of a shape. Select a gate, open **Active Gate** and use
**Make a Boolean gate**:

- **NOT** — the events of the parent that are outside the selected gate.
- **AND** / **OR** — choose a second gate in the box (one with the same parent), then press **AND** for the
  events in both, or **OR** for the events in either.

The new population appears in the tree with a name made from its parts (`Monocytes or Lymphocytes`) and follows
when the gates it is made from are moved.
