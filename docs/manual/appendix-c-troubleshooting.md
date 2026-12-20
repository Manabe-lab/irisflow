# Appendix C. Troubleshooting

## Starting

| What happens | What to do |
|---|---|
| The package starts, but no browser window appears | Wait a moment at the first start. If nothing opens, look at the console window (Windows) for the address and open it in the browser by hand. |
| macOS refuses to open `IrisFlow.app` | The package is not signed. Follow `README_macos.txt` inside the zip. |
| The window is in Japanese | Click **English** at the top right. |
| The page shows an error after an update | Reload the page (Ctrl+Shift+R) so the browser takes the new version of the screen. |

## Opening data

| What happens | What to do |
|---|---|
| A CSV file is refused | The first row must hold the column names, and every other cell must be a number ([chapter 2](02-data-and-workspaces.md)). |
| "Data not found" after opening a workspace | The data files were moved or renamed. **File ▸ Find missing data…** searches a folder you choose, by file name. The gates are kept meanwhile. |
| A workspace of another program brings no gates | Its samples are matched by file name: open the FCS files with their original names first ([chapter 12](12-exchange-with-other-software.md)). |
| Counts differ from another program | A few events at the edge of polygons and ellipses are expected; see 12.2. A large difference points to a gate or axis that was not transferred. |
| An upload to a server is refused | The size is limited by the server ([appendix B](appendix-b-server-for-several-users.md)). Ask for the data to be placed in a shared folder instead. |

## Plots and gates

| What happens | What to do |
|---|---|
| All events lie on one edge of the plot, or the populations are squeezed together | The axis scale does not fit the data. Click the axis and change the scale or its range ([chapter 3](03-plots-and-axes.md)). |
| Fluorescence populations are tilted or "smeared" along a diagonal | Check the compensation: is it applied (the grid mark in the sample row), and is the matrix right ([chapter 5](05-compensation.md))? |
| A parameter is missing from the axis lists | Parameters not used for analysis are hidden. Tick **Offer parameters not used for analysis on the axes** above the plots. |
| A gate copied to other samples sits in the wrong place for one of them | Move it on that sample only; it then stays separate from the gate of the group ([chapter 4](04-gates.md)). |
| Something was changed by mistake | **Undo** (Ctrl+Z). Removing a sample from the workspace and a few steps that say so cannot be undone. |

## Saving

| What happens | What to do |
|---|---|
| The browser was closed before the first save | Nothing is saved automatically before the first save on your own computer. Save early; from then on every change goes to `<name>.autosave.cwb` next to the workspace ([chapter 2](02-data-and-workspaces.md)). |
| The workspace must go to another computer | **File ▸ Save everything (ZIP)** takes the data along. A `.cwb` alone holds no data. |
| A saved result seems to be gone after computing again | Computing a method again replaces its result unless it was kept under a name ([chapter 10](10-high-dimensional-analysis.md)). The earlier derived file is still in `~/Irisflow/derived/`: saved results are not overwritten there. |

## Calculations

| What happens | What to do |
|---|---|
| A feature named in this manual is not on the screen | Features that need R appear only when R and the package are found ([chapter 11](11-features-that-use-r.md)); the standalone packages have none of them, and not every Python method. |
| UMAP, t-SNE or a clustering takes very long | Compute on one population instead of all events, or downsample ([chapter 10](10-high-dimensional-analysis.md)). |
| A map looks different after computing again | Check the seed and the settings in **Conditions / keep under a name…**; see also 13.4. |
| Derived parameters or maps do not change after editing the compensation | Statistics follow the compensation at once. Derived parameters, maps and clusters hold the values from the moment they were computed: compute them again. |

## Reporting a problem

When something looks wrong, note the version of IrisFlow (first line of **File ▸ Draft the Methods text…**),
what you did, and the message on the screen, and open an issue on the project's GitHub page. Do not attach
data that must stay private; a small file that shows the same problem is the most helpful.
