# 2. Data and workspaces

What IrisFlow reads, how samples are organised into groups and described with keywords, and what is stored
where when you save.

## 2.1 What can be opened

**File ▸ Open / Add…** and drag-and-drop both accept:

| | |
|---|---|
| FCS files | From conventional and spectral cytometers. The compensation stored in the file is applied when it is read. |
| CSV files | The first row holds the column names, each further row one event with numbers. Read as a sample of linear values. |
| A folder | **Add all FCS files in this folder** adds every FCS file in it. |
| An IrisFlow workspace (`.cwb`) | Reopens a saved analysis (2.5). |
| An IrisFlow template (`.cwt`) | Applies its gates and axis settings to the sample on display (2.6). |
| A ZIP made with **Save everything** | Unpacks the data and continues where the work was left. |
| Workspaces and experiment files of other software | See [chapter 12](12-exchange-with-other-software.md). |

Opening more files adds them to the samples already open. The measured files are only read, never changed.

Each row of the sample list starts with three marks:

- **◆** this sample is shown in the selected plot;
- **○** the acquisition quality, not checked until you ask for it (double-click it to check the quality and open
  the properties of the sample: acquisition information, instrument settings, compensation, keywords);
- **the grid** the compensation matrix is applied (double-click it to see or edit the matrix; chapter 5).

To take a sample out of the workspace, right-click it and choose **Remove from workspace**. This cannot be
undone; the file itself stays where it is.

## 2.2 Finding and ordering samples

- **Sort…** above the list orders the samples of the group shown by name, by acquisition time or by number of
  events. Numbers in names are compared as numbers (A2 comes before A10). **Edit ▸ Undo** restores the order.
- The **magnifier** in the heading of the list (or Ctrl+F) opens a search box for sample names.
- **Up** and **Down** in the right-click menu move one sample.
- **Expand all** and **Collapse all** open and close the gate trees of all samples.

## 2.3 Groups

A group is a set of samples that are analysed in the same way: gates are copied to a group
(**Gate ▸ Apply to group**), and the table of statistics can be limited to one.

- **All Samples** always holds every sample.
- Files opened from one folder also go into a group named after that folder.
- A sample can be in several groups. Deleting a group keeps its samples and their gates.

Click a group to list its samples. To make one, click **＋ New group**:

![Creating a group from the sample names](images/en/ch2-1-group.png)

1. Type a name and pick a colour.
2. Tick the samples in the list, or let a criterion find them: choose what to compare (the sample name or a
   keyword), how (**contains**, **equals**, …) and the value, then press **Select matches**. Several criteria
   can be combined with **＋ Add a criterion**.
3. Press **Create**.

Two options change how the group behaves:

- **Live**: samples that are added to the workspace later join the group by themselves when they meet the
  criteria.
- **Synchronised**: drawing, moving or deleting a gate applies to every sample of the group, so the gates cannot
  differ between its samples. The **Sync** box next to each group in the list switches the same thing: when it
  is off (the default), moving a gate changes only the sample you moved it on.

Double-click a group to change its name, colour or members. Dragging a sample onto a group adds it to that group
as well.

## 2.4 Keywords

Keywords describe a sample: those written by the cytometer into the FCS file (`$DATE`, the tube name, …) and
those you add yourself (genotype, treatment, dose, time point). They can be shown as columns of the sample list,
used to make groups, and put into the table of statistics and into file names on export.

To add one, right-click a sample and choose **Add / edit keyword…**:

![Adding a keyword to a sample](images/en/ch2-2-keyword.png)

Name and value are free text. With **Show as a column of the sample list** ticked, the keyword appears as a
column:

![The sample list with a keyword column and a new group](images/en/ch2-3-list.png)

**Tools ▸ View / edit keywords** lists all keywords of the sample on display. There you can change values, show
a keyword as a column, split all samples into groups by the value of a keyword (**Grouping**), and fill a
series of values into the samples of a group in list order (for a titration or a time course).

Edited and added keywords are kept in the workspace. The FCS files are not changed.

## 2.5 Saving and reopening

**File ▸ Save…** writes an **IrisFlow workspace (`.cwb`)**: the open samples, gates, axis settings,
compensation, groups, keywords, tables and layouts. It is a small file that refers to the data files and does
not contain them.

- **Reopening**: **File ▸ Open / Add…** and pick the `.cwb` file, or choose it from
  **File ▸ Recent workspaces**.
- **Automatic save**: once a workspace has been saved or opened, every change is also written to a file next to
  it, `<name>.autosave.cwb`. Your own file changes only when you save. Before the first save nothing is kept
  automatically, so save early.
- **If the data have moved**: the workspace remembers where each data file was, both as a full path and relative
  to the workspace file, so a folder that holds the workspace and its data can be moved as a whole. If files
  are not found, IrisFlow says which, keeps the gates, and offers **File ▸ Find missing data…**: choose a
  folder, and the files are searched for by name in it and below it.
- **Close workspace** in the File menu removes all samples and returns to the start screen. Changes that were
  not saved are lost; the data files are not deleted.

To hand an analysis to someone else, or to keep it together with its data, use
**File ▸ Save everything (ZIP)**: one file with the workspace and the data files it uses.

## 2.6 Templates

A template (`.cwt`) holds only the gates and axis settings of one sample, without any data. Save one with
**File ▸ Save…** and the format **IrisFlow template (.cwt)** while that sample is on display. Opening a template
later applies its gates and axis settings to the sample then on display — a quick way to start the next
experiment with the same panel.

## 2.7 Where IrisFlow writes files

| What | Where |
|---|---|
| Workspaces and templates | Where you save them |
| Automatic saves | Next to the workspace |
| Analysis results that are new data files (concatenated samples, samples with UMAP or cluster parameters, normalised samples) | `~/Irisflow/derived/<name of the data folder>/` |
| Copies of files dropped onto the window | `~/Irisflow/uploads/` |

`~` is your home folder (on Windows, your user folder). The folders can be changed with the settings listed in
the [README](../../README.md#where-files-go). Nothing is written to the folder of the measured data.
