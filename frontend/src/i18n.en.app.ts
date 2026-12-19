// English wording of labels (see i18n.ts and i18n.en.ts). Key = the Japanese label as written in the code.
const EN: Record<string, string> = {
  // gate kinds, axis transforms
  "ブール": "Boolean",
  "線形 (Linear)": "Linear",
  "対数 (Log)": "Log",
  // groups of parameters in the axis menus
  "蛍光": "Fluorescence",
  "蛍光(装置で unmix 済み)": "Fluorescence (unmixed by the instrument)",
  "散乱光": "Scatter",
  "生の検出器(スペクトル)": "Raw detectors (spectral)",
  "蛍光(計算し直した値: OLS / WLS / Poisson / NNLS / AutoSpectral)": "Fluorescence (recomputed: OLS / WLS / Poisson / NNLS / AutoSpectral)",
  "イメージング指標": "Imaging features",
  "パルス形状(H / W / T)": "Pulse shape (H / W / T)",
  "時間": "Time",
  "補正前": "Uncompensated",
  // tool bar
  "メニュー": "Menu",
  "やり直す (Ctrl+Y / Ctrl+Shift+Z)": "Redo (Ctrl+Y / Ctrl+Shift+Z)",
  "ゲートの道具": "Gate tools",
  // sample list
  "キーワード(サンプル間で値が違うもの)": "Keywords (values differ between samples)",
  // plot header: colouring and contours
  "順番: {0}": "Order: {0}",
  "平滑化: {0}": "Smoothing: {0}",
  "ランダム(既定)": "Random (default)",
  "高い値を上に": "High values on top",
  "低い値を上に": "Low values on top",
  "標準": "Normal",
  "強い": "Strong",
  "とても強い": "Very strong",
  // active gate
  "制限なし": "No limit",
  "統計量を木に追加": "Add a statistic to the tree",
  "ゲートの新しい名前": "New name of the gate",
  "中央値 (Median)": "Median",
  "平均 (Mean)": "Mean",
  "幾何平均 (Geometric Mean)": "Geometric Mean",
  "最頻値 (Mode)": "Mode",
  "ロバスト CV (Robust CV)": "Robust CV",
  "プロットで開く": "Open in the plot",
  "高度な解析の結果を開く": "Open the results in the advanced analysis",
  "EmbedSOM の地図を作る(R)": "Make an EmbedSOM map (R)",
  "すべてのクラスタを集団にする({0} 個)": "Make every cluster a population ({0})",
  "いま表示している地図({0})に対応させる": "Tie to the map on screen ({0})",
  "地図({0})との対応を外す": "Untie from the map ({0})",
  "クラスタを選んで集団にする…": "Make populations from chosen clusters…",
  "このゲートを描いたプロットを開く": "Open the plot this gate was drawn on",
  "解析条件を見る / 名前を付けて残す…": "Conditions / keep under a name…",
};
export default EN;
