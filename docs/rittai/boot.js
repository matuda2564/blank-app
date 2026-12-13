// 画面の部品(three.js など)が読み込めないと、本体のスクリプトが動かず、何も出ないまま止まる。
// そのときに理由を出すための見張り(本体とは別のふつうのスクリプト)。
// 本体が動き始めたら(window.__boot)何もしない。遅い回線でデータを読んでいる途中や、本体が出した理由を上書きしないため。
(function () {
  setTimeout(function () {
    if (window.__ready || window.__boot) return; // 部品は届いている(データの読み込み中・本体が理由を出す)
    var t = document.getElementById('loadText');
    var msg = '画面の部品を読み込めませんでした。通信を確かめて、ページを開き直してください。';
    if (t) { t.textContent = msg; return; }
    var d = document.createElement('div');
    d.textContent = msg;
    d.style.cssText = 'position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);background:#1b2538;color:#fff;border:1px solid #a33;border-radius:10px;padding:14px 18px;font-size:15px;z-index:99;max-width:86%;text-align:center';
    document.body.appendChild(d);
  }, 40000);
})();
