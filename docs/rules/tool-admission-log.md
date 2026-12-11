# 工具准入日志

| 名称 | 版本或提交 | 来源 URL | 开发成熟证据 | 无负面影响证据 | 安装日期 | 安装人 |
| --- | --- | --- | --- | --- | --- | --- |
| Obsidian Desktop | 1.15.1 | [Official release](https://github.com/obsidianmd/obsidian-releases/releases/tag/v1.15.1) | Maintained stable release, published changelog, and Windows Authenticode signature verified for Dynalist Inc. [WinGet manifest](https://github.com/microsoft/winget-pkgs/blob/master/manifests/o/Obsidian/Obsidian/1.15.1/Obsidian.Obsidian.installer.yaml) confirms the installer hash and per-user switch. | Per-user offline install. Windows Firewall rule DT-ARCH5-Obsidian-Offline-Outbound blocks outbound traffic from Obsidian.exe on all profiles. Restricted Mode is on, automatic updates are off, and 51 of 51 vault note hashes match. To undo, close and uninstall Obsidian for the current user, then remove only the named rule. | 2026-12-11 | Backend Lead |
