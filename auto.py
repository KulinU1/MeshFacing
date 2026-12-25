def collect_inputs(paths):
    extensions=('.zip','.fbx')
    return list(dict.fromkeys(p.absolute() for src in paths for p in
               (src.rglob('*') if src.is_dir() else [src])
               if p.suffix.lower() in extensions and p.is_file()))
