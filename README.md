# Veglia · 守望 — 手机端一键云打包指南

我已经把自动编译 `Veglia.apk` 的脚本 `build.yml` 放进这个仓库了。

由于 GitHub 安全策略限制外部 API 令牌直接写入 `.github/workflows/` 目录，你只需要在手机浏览器里点一下 **重命名**，把 `build.yml` 移动到 `.github/workflows/build.yml`，GitHub 云端就会自动开始打包 APK：

1. 点击上方文件列表里的 **`build.yml`**
2. 点击右上角的 **铅笔图标 (Edit)**
3. 在文件名输入框里，把 `build.yml` 改成 **`.github/workflows/build.yml`**
4. 点击绿色的 **Commit changes...** 保存
5. 等待约 1~2 分钟，回到仓库首页点击 **Releases**（或 `https://github.com/oasismarble382/veglia/releases`），直接点击 **`Veglia.apk`** 即可下载到手机安装！
