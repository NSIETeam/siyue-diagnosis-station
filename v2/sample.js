/* 示例报告页：复用 v2/report-roles.js 的渲染器，喂一份内置示例数据。
   真实记录的入口在 v2/report.html?record=<id>，示例页不读接口、不需要登录态。 */
(function () {
  'use strict';
  var root = document.getElementById('rpt-root');
  if (!root) return;
  if (!window.SiyueReport || !window.SIYUE_SAMPLE) {
    root.innerHTML = '<div class="rpt-error">示例数据没加载成功，请刷新页面；如果仍然空白，说明 <b>v2/sample-demo.js</b> 没跟着发布。</div>';
    return;
  }

  var print = document.getElementById('rpt-print');
  if (print) print.addEventListener('click', function () { window.print(); });

  try {
    window.SiyueReport.render(root, window.SIYUE_SAMPLE, { readonly: true, role: 'parent' });
  } catch (err) {
    root.innerHTML = '<div class="rpt-error"><b>排版失败：</b>' + String(err && err.message || err) + '</div>';
  }
})();
