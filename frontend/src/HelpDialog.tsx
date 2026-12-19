import { lbl, pick } from "./i18n";

const MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
const MOD = MAC ? "⌘" : "Ctrl";

/** Help: the key operations of the app in one place. */
export function HelpDialog({ onClose }: { onClose(): void }) {
  const groups: [string, [string, string][]][] = [
    [pick("全体", "Everywhere"), [
      [`${MOD}+Z`, pick("取り消す", "Undo")],
      [`${MOD}+Y / ${MOD}+Shift+Z`, pick("やり直す", "Redo")],
      [`${MOD}+F`, pick("サンプルを名前やキーワードの値で検索する(Esc でやめる)", "Search the samples by name or keyword value (Esc ends the search)")],
      ["Esc", pick("メニューを閉じる、入力をやめる", "Close a menu, leave an input")],
    ]],
    [pick("サンプルと集団の一覧", "List of samples and populations"), [
      [pick(`${MOD}+クリック`, `${MOD}+click`), pick("行を 1 つずつ選択に足す・外す", "Add a row to the selection, or take it out")],
      [pick("Shift+クリック", "Shift+click"), pick("最後にクリックした行からこの行までをまとめて選ぶ", "Select the rows from the last clicked row to this one")],
      [pick("ダブルクリック(グループ)", "Double-click (group)"), pick("グループの名前・色・サンプルを変える", "Change the name, colour and samples of the group")],
      [pick("ダブルクリック(サンプルの丸印)", "Double-click (circle of a sample)"), pick("サンプルのプロパティを開く", "Open the sample properties")],
      [pick("右クリック", "Right-click"), pick("その行のメニュー(複数選択中は、まとめて操作)", "Menu of the row (with several rows selected: acts on all of them)")],
    ]],
    [pick("プロットとゲート", "Plots and gates"), [
      [pick("矢印キー", "Arrow keys"), pick("選んだゲートを 1 ピクセル動かす(Shift で 10 ピクセル)", "Move the selected gate by one pixel (Shift: ten pixels)")],
      ["Delete / Backspace", pick("選んだゲート(または選んだ行)を削除する", "Delete the selected gate (or the selected rows)")],
      [pick("ダブルクリック(ゲート)", "Double-click (gate)"), pick("そのゲートの集団を開く", "Open the population of the gate")],
      [pick("多角形: Shift", "Polygon: Shift"), pick("辺を 45° 刻みにそろえる", "Snap the edge to steps of 45°")],
      [pick("多角形: ダブルクリック", "Polygon: double-click"), pick("多角形を閉じる", "Close the polygon")],
      ["Esc", pick("描きかけのゲートをやめる。描いていなければ、描く道具をやめて選択に戻る", "Cancel the gate being drawn; with nothing being drawn, leave the drawing tool")],
      [pick("自由配置: Alt+ドラッグ", "Free placement: Alt+drag"), pick("プロットを細かい刻み(1 ピクセル)で動かす", "Move a plot in fine steps (one pixel)")],
    ]],
    [pick("レイアウト", "Layout"), [
      [pick("矢印キー", "Arrow keys"), pick("選んだものを 1 ピクセル動かす(Shift で 10 ピクセル)", "Move the selection by one pixel (Shift: ten pixels)")],
      ["Delete / Backspace", pick("選んだものを削除する", "Delete the selection")],
      [pick("Shift+クリック", "Shift+click"), pick("選択に足す・外す", "Add to the selection, or take out")],
      [pick("Alt+ドラッグ", "Alt+drag"), pick("細かい刻み(1 ピクセル)で動かす", "Move in fine steps (one pixel)")],
      [pick("ダブルクリック(プロット)", "Double-click (plot)"), pick("プロットの書式を開く", "Open the format of the plot")],
      [pick(`文字の入力中: ${MOD}+Enter`, `While typing text: ${MOD}+Enter`), pick("入力を確定する(Esc で取りやめ)", "Finish the text (Esc cancels)")],
    ]],
  ];
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal help-dialog" role="dialog" aria-label={lbl("キー操作の一覧")}>
        <div className="modal-head">{lbl("キー操作の一覧")}</div>
        <div className="help-body">
          {groups.map(([title, rows]) => (
            <section key={title}>
              <div className="label">{title}</div>
              <table className="grid-table kw"><tbody>
                {rows.map(([k, what]) => <tr key={k}><th><kbd>{k}</kbd></th><td>{what}</td></tr>)}
              </tbody></table>
            </section>
          ))}
        </div>
        <div className="modal-foot"><span className="grow" /><button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
