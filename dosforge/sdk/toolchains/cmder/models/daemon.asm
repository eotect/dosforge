; MODEL: CMDER
; cmder 项目没有 asm 入口 —— 此文件仅承载 model 标识（model_marker）。
; cmder 是 DOS 命令执行 daemon，C 源（cmder.c）由项目 crodev.toml 的
; [sources]/[build.phases] 组织，经 daemon + tcc 编译。
bits 16
