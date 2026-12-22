# MCP Proteus — Server MCP & CLI unificat pentru Proteus 8.x Professional

Server **MCP (`stdio`) + CLI direct** pentru **Labcenter Proteus 8.x Professional** (optimizat și verificat pentru **Proteus 8.6 SP2**), care combină într-un singur pachet curat:
- Construcție binară directă `.pdsprj` din bibliotecile `.LIB` locale (fără clicuri fragile pe pixeli).
- Protecție nativă Proteus 8.6: ordonare `$MKRORIGIN`, completare proprietăți ascunse, extragere automată `.MDF` din `.LML`, tranzacții atomice cu rollback la erori.
- Compilare firmware dublă: **Arduino `.ino -> .hex`** (`arduino-cli`) + **asamblor AVR `.asm -> .hex`** integrat (zero dependențe).
- Previzualizare PNG instantanee offline (`< 0.2s`), fără a deschide Proteus.
- Control live GUI & simulare izolat pe PID (`PrintWindow` + `PostMessage`).
- Interfață CLI (`cli.py`) pentru rulare directă din **Gemini Chat** sau **PowerShell**.

---

## Instalare rapidă (după Download ZIP sau `git clone`)

1. Dezarhivează folderul `MCP Proteus` oriunde pe PC (ex. `D:\SCC\MCP Proteus`).
2. **Dublu-clic pe `Setup_Antigravity.cmd`** (sau rulează în PowerShell `.\install.ps1 -RegisterAntigravity`).
   - Creează automat `.venv` (sau refolosește mediul local dacă există), instalează dependențele, verifică Proteus 8 & Arduino CLI și înregistrează serverul în **Antigravity** (`%USERPROFILE%\.gemini\config\mcp_config.json`).
3. *(Opțional)* **Dublu-clic pe `Test_MCP.cmd`** pentru a rula toate cele 7 teste automate.

---

## Configurare manuală JSON (Antigravity / OpenCode / Cursor / Claude Desktop)

```json
{
  "mcpServers": {
    "proteus": {
      "command": "C:\\cale\\catre\\MCP Proteus\\.venv\\Scripts\\python.exe",
      "args": ["C:\\cale\\catre\\MCP Proteus\\server.py"]
    }
  }
}
```

---

## Utilizare rapidă prin CLI (PowerShell / Gemini Chat)

```powershell
python cli.py info
python cli.py search "LM35"
python cli.py device "ARDUINO UNO"
python cli.py build .\spec.json --preview --overwrite --strict
python cli.py verify .\Proiect.pdsprj --strict
python cli.py repair .\Vechi.pdsprj .\Reparat.pdsprj --overwrite
python cli.py compile .\firmware.ino
python cli.py assemble .\firmware.asm
```

## Tool-uri incluse (36)
- **Descoperire**: `proteus_info`, `proteus_search_library`, `proteus_device_info`
- **Construcție & Verificare**: `proteus_create_project`, `proteus_build_schematic`, `proteus_build_and_preview`, `proteus_inspect_project`, `proteus_verify_project`, `proteus_repair86`, `proteus_render_preview`
- **Editare Componente**: `proteus_place_component`, `proteus_move_component`, `proteus_delete_component`, `proteus_set_component`
- **Editare Fire & Semnale**: `proteus_connect`, `proteus_tap`, `proteus_add_terminal`, `proteus_add_wire_label`, `proteus_delete_wire`
- **Simulare & Backup**: `proteus_add_generator`, `proteus_add_pwl`, `proteus_add_probe`, `proteus_set_rails`, `proteus_backup`
- **Firmware**: `proteus_compile_arduino`, `proteus_assemble_avr`
- **Proteus Live & GUI**: `proteus_launch`, `proteus_close`, `proteus_focus`, `proteus_windows`, `proteus_sim_control`, `proteus_screenshot`, `proteus_gui_click`, `proteus_gui_wire`, `proteus_gui_keys`, `proteus_gui_type`

---

## Licență
Distribuit sub **MIT License** (vezi `LICENSE` și `NOTICE.md`).
