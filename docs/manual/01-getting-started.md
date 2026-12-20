# 1. Getting started

This chapter goes once through a whole analysis: start IrisFlow, open FCS files, draw two gates, copy them to
the other samples, read the statistics and save the work. It takes about ten minutes. Any set of FCS files will
do; the pictures use four synthetic files with two scatter and two fluorescence parameters.

## 1.1 Start IrisFlow

IrisFlow runs on your own computer and shows its window in the web browser. Nothing is sent anywhere.

- **Windows package**: start IrisFlow from the Start menu or the desktop shortcut (installer), or double-click
  `IrisFlow.bat` in the unpacked folder (portable version). A console window opens and, after a moment, IrisFlow
  appears in the browser. Closing the console window stops IrisFlow.
- **macOS package**: double-click `IrisFlow.app`. The package is not signed, so the first start needs one extra
  step that is described in `README_macos.txt` inside the zip.
- **From the source**: follow "Install and run" in the [README](../../README.md).

The first time, the window opens in Japanese. Click **English** at the top right to switch; the choice is
remembered by the browser, and the workspace stays as it is. The same button (now **日本語**) switches back.

## 1.2 Open the files

1. Choose **File ▸ Open / Add…**.
2. Go to the folder with your data: type or paste its path and press **Move**, or click through the folders.
   **↑** goes one folder up.
3. Click one file to add it, or **Add all FCS files in this folder**.

You can also drag files or folders from the file manager onto the window. Dropped files are copied into the
IrisFlow folder, so for large data sets **Open / Add…** is the better way: the files are read where they are.

IrisFlow never changes the measured files.

![The window after opening four files](images/en/ch1-1-main.png)

The window has three parts:

- **Left: Samples and populations.** The groups at the top, and below them the samples with their gates as a
  tree. Files opened from one folder are also put in a group named after the folder. Click a sample to show it.
- **Centre: the plot** of the sample and population you clicked. The line above it says which one
  (`Control_1.fcs › All events · 60,000`).
- **Top: the menus and the gate tools** (rectangle, polygon, freehand, automatic, ellipse, quadrant and others).
  Rest the pointer on a tool to read what it does.

The parameter of the X axis is chosen in the box under the plot, the one of the Y axis in the box at its left.
Choosing **Histogram** for Y turns the plot into a histogram.

## 1.3 Draw the first gate

1. Click the **Rectangle** tool (the first one).
2. Drag across the plot around the cells you want — here the lymphocytes on FSC-A against SSC-A.
3. A box asks for the name. Type one (`Lymphocytes`) and press **OK**.

![Naming a new gate](images/en/ch1-2-gate-name.png)

The gate now appears under the sample in the tree, with its percentage of the parent population and its number
of events. To change it, drag the gate to move it or drag a corner to reshape it; the numbers follow at once.
**Edit ▸ Undo** (Ctrl+Z) takes back the last step.

## 1.4 Gate inside the gate

1. **Double-click the gate.** The plot now shows only the events inside it, and the line above the plot reads
   `Control_1.fcs › Lymphocytes`. **▲ Parent** goes back out.
2. Choose the two markers on the axes — here `Comp-CD4 : BV421-A` for X and `Comp-CD8 : APC-A` for Y. `Comp-`
   marks a parameter with the compensation applied.
3. Click the **Quad** tool, then click once where the four populations meet.

![A quadrant gate inside the lymphocytes](images/en/ch1-3-quadrants.png)

The four quadrants become four populations under `Lymphocytes`, named after the markers (`Q1: CD4− , CD8+`
and so on). Drag the crossing point to adjust them.

## 1.5 Copy the gates to the other samples

So far only the first sample has gates. Choose **Gate ▸ Apply to group**: the gates of the sample on display
are copied to every sample of the group selected at the left (here **All Samples**). A message at the bottom
says how many samples were changed.

![All samples with the same gates](images/en/ch1-4-group.png)

Click another sample, or one of its populations, to look at it. **◀** and **▶** above the plot step through
the samples. If one sample needs a slightly different gate, move the gate on that sample only; applying to the
group again would replace it.

## 1.6 Read the statistics

- **In the tree**: the percentage of the parent and the count of every population.
- **Under the plot**: click **Statistics: …** at the bottom to open a panel with the median, mean, geometric
  mean, CV and other values of the population on display, for the two parameters of the plot.
- **For all samples at once**: click **Table Editor** at the top.

![The table of statistics](images/en/ch1-5-table.png)

The table has one row per sample and, to start with, the count and the percentage of the parent for every
population. Tick statistics (**Median**, **Mean**, …) and channels to add columns. **Save CSV** and
**Save Excel** write the table to a file. Chapter 7 describes the table in full.

## 1.7 Save

Choose **File ▸ Save…**, go to the folder where the workspace should be kept, type a name, leave the format at
**IrisFlow workspace (.cwb)** and press **Save**. A message at the bottom shows where the file was written.

A workspace file is small: it holds the gates, the axis settings, the compensation, the tables and the layouts,
and it *refers* to the data files without containing them. Keep the data files where they are. To continue
later, choose **File ▸ Open / Add…** and pick the `.cwb` file.

To move an analysis to another computer together with its data, use **File ▸ Save everything (ZIP)**.

## Where to go next

- More kinds of gates, and gates that differ between samples: chapter 4.
- Plot types, axis scaling and overlays: chapter 3.
- Figures for a paper or a slide: chapter 9.
- **Help ▸ Keyboard and mouse shortcuts…** lists the shortcuts.
- **Help ▸ Manual (opens on GitHub)** opens this manual in a new tab, in the language of the screen.
