# Third-Party Open-Source Software Licenses & Notices

**OpenNDE Studio** (developed by **Vietnam Inspection Solutions Co., Ltd. — VISCO**, [https://visco.com.vn](https://visco.com.vn)) is licensed under the **MIT License** (see `LICENSE`) and builds upon the open-source specifications and libraries listed below.

All copyright notices and license conditions of upstream and third-party components are preserved in both source and Windows binary distributions.

---

## 1. Upstream Specification & JSON Schemas

| Component | Copyright / Origin | License |
| :--- | :--- | :--- |
| **NDE Open File Format** (`Properties-Schema-4.4.0.json`, `Setup-Schema-4.4.0.json`, documentation) | Copyright (c) 2025 Evident — [Evident-Industrial/NDE_Open_File_Format](https://github.com/Evident-Industrial/NDE_Open_File_Format) | **MIT License** |

**Trademark & Non-Affiliation Notice:** `Evident®`, `OmniScan™`, `OmniPC™`, `WeldSight™`, `MXU™`, `PipeWIZARD™`, `AeroView™`, `NORTEC™`, and `UNIS™` are trademarks or registered trademarks of Evident Corporation or its affiliates. OpenNDE Studio is an independent open-source application maintained by VISCO and is not affiliated with, endorsed by, or officially supported by Evident Corporation.

---

## 2. Runtime & Library Dependencies Bundled in Windows Releases

| Library | Purpose | License | Upstream Project |
| :--- | :--- | :--- | :--- |
| **PySide6 / Qt 6 (Qt for Python)** | Cross-platform desktop GUI framework | **GNU LGPL v3** (and GPL v2/v3 / Commercial) | [qt.io](https://www.qt.io/) / [PySide6](https://wiki.qt.io/Qt_for_Python) |
| **PyQtGraph** | Hardware-accelerated 2D ultrasonic scientific plotting | **MIT License** | [pyqtgraph.org](https://www.pyqtgraph.org/) |
| **h5py** | Python interface to the HDF5 binary data format | **BSD-3-Clause License** | [h5py.org](https://www.h5py.org/) |
| **HDF5 C Library** | Hierarchical Data Format 5 storage engine | **BSD-3-Clause-style HDF5 License** (The HDF Group) | [hdfgroup.org](https://www.hdfgroup.org/) |
| **NumPy** | Numerical array computing & S-Scan reconstruction | **BSD-3-Clause License** | [numpy.org](https://numpy.org/) |
| **SciPy** | Scientific signal processing utilities | **BSD-3-Clause License** | [scipy.org](https://scipy.org/) |
| **fastjsonschema** | Fast JSON Schema compilation & validation | **BSD-3-Clause License** | [github.com/horejsek/python-fastjsonschema](https://github.com/horejsek/python-fastjsonschema) |
| **Pillow** | Image handling utilities | **MIT-CMU License** | [python-pillow.org](https://python-pillow.org/) |
| **Python 3.12 Runtime** | Embedded Python interpreter | **PSF License 2.0** | [python.org](https://www.python.org/) |

---

## 3. GNU LGPL v3 Compliance Notice for Qt 6 / PySide6

Prebuilt Windows distributions of OpenNDE Studio (`OpenNDE_Studio_Setup_*_x64.exe` and `OpenNDE_Studio_*_Windows_x64_Portable.zip`) use **PySide6 (Qt for Python)** and **Qt 6** under the terms of the **GNU Lesser General Public License, version 3 (LGPLv3)**:

1. **Dynamic Linking / Library Replacement**: OpenNDE Studio is packaged in PyInstaller *one-directory* (`COLLECT`) mode so that the Qt 6 and PySide6 shared libraries (`Qt6*.dll`, `PySide6/*.pyd`) remain separate, dynamically loaded files inside the installation directory. Users are free to replace or relink these libraries with compatible modified versions of Qt 6 / PySide6.
2. **Reverse Engineering for Debugging**: In accordance with LGPLv3 Section 4(d), no restrictions are placed on reverse engineering for debugging modifications to the LGPLv3-covered libraries.
3. **Corresponding Source Code**: Complete unmodified source code for Qt 6 and PySide6 is publicly available from The Qt Company at [https://download.qt.io/official_releases/qt/](https://download.qt.io/official_releases/qt/) and [https://code.qt.io/cgit/pyside/pyside-setup.git/](https://code.qt.io/cgit/pyside/pyside-setup.git/). Full OpenNDE Studio source code is publicly available under the MIT License at [https://github.com/khanhntq/NDE_Open_File_Format_VISCO](https://github.com/khanhntq/NDE_Open_File_Format_VISCO).
4. **LGPLv3 License Text**: The complete text of the GNU LGPL v3 is available at [https://www.gnu.org/licenses/lgpl-3.0.txt](https://www.gnu.org/licenses/lgpl-3.0.txt).
