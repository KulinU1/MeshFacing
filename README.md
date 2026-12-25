# MeshFacing

I got tired of fixing crooked scans, inconsistent scales and misplaced pivots by hand. MeshFacing prepares reconstructed meshes for Unreal Engine and other 3D tools, right on your Windows machine.

**Windows x64 · Chinese desktop UI · MIT · No AI inference or cloud calls**

> [!WARNING]
> Work on a copy. Processing **overwrites FBX and ZIP files in place**. On the first automatic pass, a missing or unrecognized size tag defaults to **0.1×**. Back up the entire input folder outside the scan path before starting.

## What it does

1. Scan a folder, a binary FBX or a ZIP containing FBX files. Filter previously processed assets and review the current batch separately.
2. Estimate a stable base and a likely front from the mesh. The solver uses support points, parallel rays, depth variation and symmetry. It aims for **+X forward, +Z up** with a bottom-center pivot.
3. Check scale against broad size ranges. A sidecar such as `Chair_tag.json` with `{"mainTag":"chair"}` selects a local rule in [size_rules.json](size_rules.json). Geometry alone cannot establish real-world size.
4. Inspect the three views, compare with a 1.8 m figure, or use the 3D editor to rotate the asset and move its pivot. View rotations are previews until you apply them. Manual corrections take priority.

MeshFacing works **after mesh reconstruction**, including meshes derived from 3D Gaussian splatting or photogrammetry. Use a supported binary FBX with one static, triangulated mesh. Raw splats, PLY, OBJ, glTF, rigs and multi-object scenes are outside this workflow. Symmetric objects may have several valid fronts. Check the log for unsupported files and failed support checks.

## Keep multiple resolutions aligned

Scan the parent folder with matching exports like these.

```text
Chair/
  ChairOutput10%/SM_Chair_10%.fbx
  ChairOutput25%/SM_Chair_25%.fbx
  ChairOutputRaw/SM_Chair_Raw.fbx
```

The list groups these as one asset. Start with tiers sharing the same original coordinate frame and scale. MeshFacing propagates the transform across matching tiers while preserving each mesh's detail. It does not generate new LODs. The high tier can also use `100%`.

ZIP-only inputs can be processed directly. For matching export folders, the folder takes priority and the corresponding ZIP is rebuilt or created. **Files present only in an older ZIP can be lost.**

## Build and run

Use 64-bit CPython 3.10 and Visual Studio 2022 Build Tools with Desktop development with C++. Open an **x64 Native Tools Command Prompt** in the repository root.

```bat
py -3.10 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install -r requirements.txt
cl /nologo /O2 /EHsc /std:c++17 /LD rays.cpp /Fe:rays.dll
python desktop.py
```

Run the smoke tests from the same prompt. They use synthetic geometry and temporary files.

```bat
python test_geometry.py
python test_group_count.py
set QT_QPA_PLATFORM=offscreen
python test_confirm.py --child asis start 0
set QT_QPA_PLATFORM=
```

For an optional desktop build, run `python -m pip install pyinstaller` followed by `python -m PyInstaller MeshFacing.spec`. Keep the entire `dist\MeshFacing` directory together.

## 中文快速上手

先在扫描目录外备份原件。选择文件夹、FBX 或 ZIP，扫描后勾选需要处理的物品，再开始处理。程序会直接写回源文件。首次自动处理时，尺寸标签缺失或未匹配的模型会缩小到原来的 **0.1 倍**。

展开物品可以查看不同精度的模型。三视图旋转仅作预览，点击“设为正面”提交。底面选错时可进入三维调整，旋转模型并移动轴心。使用尺寸对比检查比例，最后核对各档次和处理日志。符合命名规则的同名文件夹与 ZIP 并存时，以文件夹为准重新打包。

## License

MeshFacing source is available under the [MIT License](LICENSE). Dependencies including Qt for Python, NumPy, SciPy, Pillow, OpenCV and ufbx retain their own licenses. Review their redistribution terms before distributing a bundled application.
