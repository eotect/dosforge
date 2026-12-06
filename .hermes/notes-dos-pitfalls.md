# DOS/DOSBox 教训（crodev 调试实录）

1. DOS 重定向不支持 2>&1 —— 分文件 + type 合并。
2. DOS 命令行上限 127 字符；cmder system() 还要追加 " > output"，
   超长命令被截断 → 静默失败。builder 自动 rsp 化（>100 字符 →
   c:\build\cmder_NNNN.rsp，命令变 "tool @rsp"）。
3. TLINK 启动模块是 c0s.obj（不是 c0s.lib）。
4. cmd 的 %errorlevel% 在 || / 括号块里是解析期展开 —— .bat 里用
   字面量 exit code。
5. 分离启动的 DOSBox：stdin/stdout/stderr 全 DEVNULL；其 .bat 脚本
   在 box 逐行读取期间不能删除。
6. cmder daemon 生命周期（用户澄清）：dos_prepare 的 box 里
   "cmder.exe -q" 阻塞脚本行；用户自带的尾部 "-c exit" 会在
   dos_exit 让 cmder 返回后关闭 box。因此：
   - daemon-launch 脚本的 build.ok 哨兵必须写在 daemon 行**之前**；
   - builder 不得给 daemon phase 添加自己的 exit；
   - dos_exit 只退出 cmder，DOSBox 由脚本尾部 exit 关闭。
