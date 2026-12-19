IrisFlow for macOS (Apple silicon: M1 or later)
===============================================

[日本語]
1. zip を展開し、Irisflow.app を「アプリケーション」フォルダへ移します。
2. 初回だけ、「ターミナル」で次の 1 行を実行します(Apple の署名がないアプリのため)。
       xattr -dr com.apple.quarantine /Applications/Irisflow.app
   これをしないと「開けません」「壊れています」と表示されます。
3. Irisflow.app をダブルクリックすると、少ししてブラウザで IrisFlow が開きます
   (初回は数十秒かかることがあります)。もう一度アイコンを押すと、起動中なら
   ブラウザだけが開きます。
4. 終わるときは、「ファイル → 保存…」で保存してから、ブラウザの IrisFlow のタブを
   閉じます。タブを閉じて 10 分たつと、IrisFlow は自動で終了します。そのとき開いて
   いた解析は、保存済みのワークスペースの隣の自動保存か、
   ~/Irisflow/workspaces/closed_<日時>.autosave.cwb に残ります。

- Python は同梱しています。ほかに何も入れる必要はなく、インターネット接続も不要です。
- R を使う機能(バッチ補正の一部、PeacoQC など)は、この版には入っていません。
- PhenoGraph のクラスタリングは Intel 用のプログラムを使うため、Rosetta 2 が必要です
  (入っていなければ、ターミナルで softwareupdate --install-rosetta)。
- うまく起動しないときは ~/Library/Logs/Irisflow.log を見てください。

[English]
1. Unzip and move Irisflow.app to the Applications folder.
2. Once, run this line in Terminal (the app is not signed by Apple):
       xattr -dr com.apple.quarantine /Applications/Irisflow.app
   Without it macOS says the app "cannot be opened" or "is damaged".
3. Double-click Irisflow.app: after a moment IrisFlow opens in your browser (the first
   start can take some tens of seconds). Starting it again while it runs just opens
   the browser.
4. To quit, save with File > Save, then close the IrisFlow tab. IrisFlow stops by itself
   10 minutes after the tab was closed. What was open then is kept in the automatic save
   next to the saved workspace, or in ~/Irisflow/workspaces/closed_<time>.autosave.cwb.

- Python is included; nothing else needs to be installed and no internet connection is needed.
- The features that use R (some batch corrections, PeacoQC and others) are not part of this version.
- PhenoGraph clustering uses a program built for Intel, so it needs Rosetta 2
  (if it is not installed: softwareupdate --install-rosetta in Terminal).
- If it does not start, see ~/Library/Logs/Irisflow.log.
