- **交互式输入** `MUSIC_PATH`，直接回车则使用默认值 `D:\CloudMusic`
- **非递归扫描** 目录下直接存在的音乐文件（支持 `.mp3` / `.flac` / `.m4a` / `.ogg` / `.opus` / `.wav` 等常见格式）
- **读取内嵌封面** 通过 `mutagen` 解析标签，用 `Pillow` 获取图片宽高
- 对每个文件打印 artwork 的尺寸（`宽度×高度`）、文件大小（KB）、MIME 类型
- 最后汇总统计有/无封面的文件数量

支持的格式覆盖了主流标签体系：

| 格式 | 标签类型 |
|------|----------|
| MP3 | ID3 APIC |
| FLAC | Picture block |
| M4A/MP4 | `covr` atom |
| Ogg Vorbis/Opus | METADATA_BLOCK_PICTURE |

运行前请确保安装了依赖：

```bash
pip install mutagen Pillow
```

**命令行参数**
- `python artwork.py` — 交互式输入路径
- `python artwork.py D:\CloudMusic` — 直接传路径
- `python artwork.py D:\CloudMusic -d` — 按时长降序排列
- `python artwork.py D:\CloudMusic -b` — 按比特率降序排列
- `python artwork.py D:\CloudMusic -d -b` — 按时长优先，比特率次之

**输出格式**
```
[  1/195] song.flac  3:42  1411 kbps
           artwork  640×640  721.5 KB  image/jpeg    ← 绿色
[  2/195] song2.mp3  4:15  320 kbps
           (no artwork)                              ← 黄色
[  3/195] song3.wav  5:01  1411 kbps
           (parse error: ...)                        ← 红色
```

- 第一行：`文件名  时长  比特率`
- 第二行：artwork 信息（绿色）/ 无封面（黄色）/ 解析错误（红色）