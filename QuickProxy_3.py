bl_info = {
    "name": "QuickProxy",
    "author": "Kyokaz, Claude",
    "version": (1, 1, 0),
    "blender": (3, 2, 0),
    "location": "View3D > Sidebar > Proxy",
    "description": "Automates mesh and curve proxy creation with decimate modifiers",
    "category": "Mesh",
}

import bpy
from bpy.types import Panel, Operator, PropertyGroup
from bpy.props import (
    FloatProperty, EnumProperty, PointerProperty, StringProperty,
    BoolProperty, CollectionProperty, IntProperty,
)

class ProxyCollectionItem(PropertyGroup):
    """One sub-collection of the Final master, with an include toggle"""
    name: StringProperty(name="Collection")
    include: BoolProperty(
        name="Include",
        description="Proxy this sub-collection (and its contents)",
        default=True
    )
    depth: IntProperty(default=0)

def sync_collection_filter(settings):
    """Rebuild the include/exclude list from the Final master collection's
    sub-collections, preserving any include states the user already set."""
    filt = settings.collection_filter
    final_master = settings.final_master_collection

    # Remember current include states (keyed by collection name)
    previous = {item.name: item.include for item in filt}

    filt.clear()

    if not final_master:
        return

    def walk(col, depth):
        for child in col.children:
            item = filt.add()
            item.name = child.name
            item.depth = depth
            item.include = previous.get(child.name, True)
            walk(child, depth + 1)

    walk(final_master, 0)

def get_excluded_collection_names(settings):
    """Names of sub-collections the user has unchecked"""
    return {item.name for item in settings.collection_filter if not item.include}

def _update_final_collection(self, context):
    """Repopulate the advanced filter when the Final master collection changes"""
    sync_collection_filter(self)

class ProxySettings(PropertyGroup):
    decimate_mode: EnumProperty(
        name="Mode",
        description="Choose between auto and manual decimate values",
        items=[
            ('AUTO', "Auto", "Automatically calculate decimate based on polygon count"),
            ('MANUAL', "Manual", "Manually set decimate value"),
        ],
        default='AUTO'
    )
    
    manual_decimate_value: FloatProperty(
        name="Ratio",
        description="Manual decimate modifier ratio",
        default=0.5,
        min=0.01,
        max=1.0,
        step=1,
        precision=3,
        subtype='FACTOR'
    )
    
    auto_min_decimate_value: FloatProperty(
        name="Min Ratio",
        description="Minimum decimate ratio for auto mode",
        default=0.05,
        min=0.01,
        max=1.0,
        step=1,
        precision=3,
        subtype='FACTOR'
    )
    
    auto_max_decimate_value: FloatProperty(
        name="Max Ratio",
        description="Maximum decimate ratio for auto mode",
        default=0.5,
        min=0.01,
        max=1.0,
        step=1,
        precision=3,
        subtype='FACTOR'
    )
    
    
    affix_text: StringProperty(
        name="Affix",
        description="Text added to proxy collection/object names (e.g. '_proxy')",
        default="_proxy"
    )

    affix_mode: EnumProperty(
        name="Position",
        description="Add the affix as a suffix or prefix",
        items=[
            ('SUFFIX', "Suffix", "Add after the name (e.g. Body_proxy)"),
            ('PREFIX', "Prefix", "Add before the name (e.g. _proxyBody)"),
        ],
        default='SUFFIX'
    )

    affix_apply_collections: BoolProperty(
        name="Collections",
        description="Apply the affix to the top-level proxy collection names "
                    "(the direct children of the Final master collection)",
        default=True
    )

    affix_apply_subcollections: BoolProperty(
        name="Sub-Collections",
        description="Apply the affix to nested proxy sub-collection names "
                    "(collections deeper than the top level)",
        default=True
    )

    affix_apply_objects: BoolProperty(
        name="Objects",
        description="Apply the affix to proxy object names",
        default=True
    )

    update_existing: BoolProperty(
        name="Update Existing",
        description=("Rebuild proxies that already exist (matched by the affixed "
                     "name inside the Proxy collection). When off, existing "
                     "proxies are left untouched so another pass only adds new ones"),
        default=False
    )

    show_advanced: BoolProperty(
        name="Advanced",
        description="Show per-sub-collection include/exclude options",
        default=False
    )

    collection_filter: CollectionProperty(type=ProxyCollectionItem)

    final_master_collection: PointerProperty(
        name="Final",
        description="Select the master collection containing final meshes and curves",
        type=bpy.types.Collection,
        update=_update_final_collection
    )
    
    proxy_master_collection: PointerProperty(
        name="Proxy", 
        description="Select the master collection for proxy meshes and curves",
        type=bpy.types.Collection
    )

def build_proxy_name(base_name, settings, target):
    """Build a proxy name from a base name using the affix settings.

    target is 'COLLECTION' (top-level collection), 'SUBCOLLECTION' (nested
    collection) or 'OBJECT'. Returns the base name unchanged when the affix is
    disabled for that target or the affix text is empty.
    """
    if target == 'COLLECTION':
        enabled = settings.affix_apply_collections
    elif target == 'SUBCOLLECTION':
        enabled = settings.affix_apply_subcollections
    else:  # OBJECT
        enabled = settings.affix_apply_objects

    affix = settings.affix_text.strip()

    if not enabled or not affix:
        return base_name

    if settings.affix_mode == 'PREFIX':
        return f"{affix}{base_name}"
    return f"{base_name}{affix}"

def is_object_in_collection_tree(obj, collection):
    """True if obj is linked anywhere inside collection or its descendants"""
    if obj is None or collection is None:
        return False

    for o in collection.objects:
        if o == obj:
            return True

    for child in collection.children:
        if is_object_in_collection_tree(obj, child):
            return True

    return False

def is_proxy_object(obj, settings):
    """True if obj is a proxy - identified by living inside the proxy master
    collection when one is set, otherwise by the configured affix in its name."""
    if not obj or obj.type not in ['MESH', 'CURVE']:
        return False

    proxy_master = settings.proxy_master_collection
    if proxy_master:
        return is_object_in_collection_tree(obj, proxy_master)

    affix = settings.affix_text.strip()
    return bool(affix) and affix in obj.name

def validate_collections(settings):
    """Validate that collections are properly set and not conflicting"""
    if not settings.final_master_collection or not settings.proxy_master_collection:
        return False, "Please select both master collections"
    
    final_col = settings.final_master_collection
    proxy_col = settings.proxy_master_collection
    
    # Check if they're the same collection
    if final_col == proxy_col:
        return False, "Final and Proxy collections cannot be the same"
    
    # Check if proxy collection is a child of final collection
    def is_child_collection(parent, child):
        for c in parent.children:
            if c == child or is_child_collection(c, child):
                return True
        return False
    
    if is_child_collection(final_col, proxy_col):
        return False, "Proxy collection cannot be inside the Final collection"
    
    # Check if final collection is a child of proxy collection
    if is_child_collection(proxy_col, final_col):
        return False, "Final collection cannot be inside the Proxy collection"
    
    # Check if collection names suggest they might be swapped
    affix = settings.affix_text.strip()
    if settings.affix_apply_collections and affix and affix.lower() in final_col.name.lower():
        return False, f"Warning: Final collection appears to be a proxy collection (contains '{affix}')"

    return True, ""

def ensure_collection_exists(collection_name, parent_collection=None):
    """Ensure a collection with this name exists directly under parent_collection.

    Only reuses a collection that is already a direct child of the intended
    parent - a same-named collection elsewhere (e.g. a final collection when the
    affix is disabled) must NOT be reused, or proxies would be linked into it.
    """
    parent = parent_collection if parent_collection else bpy.context.scene.collection

    for child in parent.children:
        if child.name == collection_name:
            return child

    new_collection = bpy.data.collections.new(collection_name)
    parent.children.link(new_collection)
    return new_collection

def find_object_collection_path(obj, master_collection):
    """Find the collection path of an object within a master collection"""
    def search_in_collection(collection, target_obj, path=[]):
        # Check if object still exists and is valid
        if not target_obj or target_obj.name not in bpy.data.objects:
            return None
            
        # Check if the target object is in this collection
        try:
            if target_obj.name in [o.name for o in collection.objects if o and o.name in bpy.data.objects]:
                return path + [collection]
        except ReferenceError:
            # Object has been removed, skip it
            return None
        
        for child_col in collection.children:
            result = search_in_collection(child_col, target_obj, path + [collection])
            if result:
                return result
        return None
    
    return search_in_collection(master_collection, obj)

def resolve_proxy_collection(collection_path, proxy_master_col, settings, cache):
    """Resolve (creating as needed) the proxy collection for the final collection
    at the end of collection_path.

    `cache` maps each final collection -> its proxy collection by *reference* and
    must persist for the whole generation run. This guarantees every proxy
    collection is created at most once: even if its requested name collides with
    an existing datablock and Blender appends '.001', the cached reference is
    reused instead of the name being looked up again (which would keep spawning
    duplicates). Only the collections on this object's path are created, so
    excluded/unused branches never produce empty proxy collections.
    """
    if not collection_path:
        return None

    final_master = collection_path[0]
    cache.setdefault(final_master, proxy_master_col)

    for i in range(1, len(collection_path)):
        final_col = collection_path[i]
        if final_col in cache:
            continue

        parent_final = collection_path[i - 1]
        proxy_parent = cache[parent_final]

        # Direct children of the master are top-level; anything deeper is a sub
        target = 'COLLECTION' if parent_final is final_master else 'SUBCOLLECTION'
        proxy_name = build_proxy_name(final_col.name, settings, target)
        cache[final_col] = ensure_collection_exists(proxy_name, proxy_parent)

    return cache[collection_path[-1]]

def calculate_curve_complexity(obj):
    """Calculate approximate complexity for curve objects"""
    if not obj.data or obj.type != 'CURVE':
        return 0
    
    curve_data = obj.data
    total_complexity = 0
    
    for spline in curve_data.splines:
        # Base points in the spline
        point_count = len(spline.points) if spline.type == 'NURBS' else len(spline.bezier_points)
        if point_count == 0:
            continue
            
        # Resolution affects how many segments each point creates
        resolution = spline.resolution_u
        
        # Each point creates multiple segments based on resolution
        segments = point_count * resolution
        
        # If spline is cyclic, it connects back to start
        if spline.use_cyclic_u:
            segments += resolution
            
        total_complexity += segments
    
    # Factor in bevel which can add significant geometry
    if curve_data.bevel_depth > 0:
        bevel_resolution = curve_data.bevel_resolution
        # Bevel creates geometry around the curve perimeter
        total_complexity *= (bevel_resolution + 1) * 4  # Approximate multiplier for bevel geometry
    
    # Factor in taper which affects geometry density
    if curve_data.taper_object:
        total_complexity *= 1.5  # Taper can increase complexity
        
    return max(1, int(total_complexity))

def calculate_auto_decimate(obj, min_ratio=0.05, max_ratio=0.5):
    """Calculate decimate value based on target proxy polygon count"""
    if not obj.data:
        return None  # Don't decimate objects without data
    
    # Calculate complexity based on object type
    if obj.type == 'MESH':
        # Get effective polygon count (considering subdivision)
        base_poly_count = len(obj.data.polygons)
        subdivision_multiplier = 1
        
        for modifier in obj.modifiers:
            if modifier.type in ['SUBSURF', 'MULTIRES'] and modifier.show_viewport:
                levels = modifier.levels
                subdivision_multiplier *= (4 ** levels)
        
        effective_poly_count = base_poly_count * subdivision_multiplier
        
    elif obj.type == 'CURVE':
        # Use curve complexity calculation
        effective_poly_count = calculate_curve_complexity(obj)
        
    else:
        # Unsupported object type
        return None
    
    # Skip decimation for simple geometry (like cubes, simple primitives)
    if effective_poly_count <= 50:
        return None  # Don't decimate simple geometry
    
    # Define target polygon ranges for proxy models
    # Very low detail proxy: 50-200 polys
    # Low detail proxy: 200-500 polys  
    # Medium detail proxy: 500-1000 polys
    # High detail proxy: 1000-2000 polys
    
    # Calculate decimate ratio to achieve target polygon count
    if effective_poly_count > 1000000:  # 1M+ polys -> aim for ~500 polys
        target_polys = 500
    elif effective_poly_count > 500000:  # 500K+ polys -> aim for ~750 polys
        target_polys = 750
    elif effective_poly_count > 200000:  # 200K+ polys -> aim for ~1000 polys
        target_polys = 1000
    elif effective_poly_count > 100000:  # 100K+ polys -> aim for ~1250 polys
        target_polys = 1250
    elif effective_poly_count > 50000:   # 50K+ polys -> aim for ~1500 polys
        target_polys = 1500
    elif effective_poly_count > 20000:   # 20K+ polys -> aim for ~1750 polys
        target_polys = 1750
    elif effective_poly_count > 10000:   # 10K+ polys -> aim for ~2000 polys
        target_polys = 2000
    elif effective_poly_count > 5000:    # 5K+ polys -> aim for ~2500 polys
        target_polys = 2500
    elif effective_poly_count > 2000:    # 2K+ polys -> aim for ~1500 polys
        target_polys = 1500
    elif effective_poly_count > 1000:    # 1K+ polys -> aim for ~800 polys
        target_polys = 800
    elif effective_poly_count > 500:     # 500+ polys -> aim for ~400 polys
        target_polys = 400
    elif effective_poly_count > 200:     # 200+ polys -> aim for ~150 polys
        target_polys = 150
    else:                                # 50-200 polys -> minimal reduction
        target_polys = max(50, effective_poly_count * 0.85)
    
    # Calculate ratio to achieve target
    decimate_ratio = target_polys / effective_poly_count
    
    # Ensure we never exceed the specified max ratio
    decimate_ratio = min(decimate_ratio, max_ratio)
    
    # Ensure minimum decimation doesn't go below specified min_ratio
    decimate_ratio = max(decimate_ratio, min_ratio)
    
    return decimate_ratio

def duplicate_object_to_proxy(source_obj, proxy_collection):
    """Duplicate object (data API) and add to proxy collection.

    Uses obj.copy() instead of bpy.ops.object.duplicate() so the source is
    never selected, mutated, or moved. The operator-based approach could fail
    silently when the source was hidden/excluded from the view layer (common in
    batch mode), leaving bpy.context.object pointing at the ORIGINAL and causing
    it to be unlinked/renamed into the proxy collection - i.e. the original was
    destroyed instead of duplicated.
    """
    # Check if source object still exists
    if not source_obj or source_obj.name not in bpy.data.objects:
        return None

    try:
        # Full, independent copy of the object and its data block
        proxy_obj = source_obj.copy()
        if source_obj.data is not None:
            proxy_obj.data = source_obj.data.copy()

        # Give the proxy its own animation action so edits don't affect the final
        if source_obj.animation_data and source_obj.animation_data.action:
            proxy_obj.animation_data.action = source_obj.animation_data.action.copy()

        # Link only to the proxy collection (copy() starts unlinked)
        proxy_collection.objects.link(proxy_obj)

    except ReferenceError:
        # Source object was removed during operation
        return None

    return proxy_obj

def remove_specific_modifiers(proxy_obj):
    """Remove SUBSURF, BEVEL, and MULTIRES modifiers from proxy objects"""
    if not proxy_obj:
        return
        
    target_types = ['SUBSURF', 'BEVEL', 'MULTIRES']
    
    # Collect modifiers to remove (reverse iteration to avoid index issues)
    modifiers_to_remove = [mod for mod in proxy_obj.modifiers if mod.type in target_types]
    
    for modifier in modifiers_to_remove:
        proxy_obj.modifiers.remove(modifier)

def add_decimate_modifier(obj, decimate_value):
    """Add decimate modifier to a mesh object.

    DECIMATE is a mesh-only modifier; curves and other types are skipped
    (their resolution is reduced separately via simplify_curve_proxy).
    """
    if not obj or obj.type != 'MESH':
        return None

    # Remove existing decimate modifiers
    for modifier in list(obj.modifiers):
        if modifier.type == 'DECIMATE':
            obj.modifiers.remove(modifier)

    # Add new decimate modifier
    decimate_mod = obj.modifiers.new(name="Proxy_Decimate", type='DECIMATE')
    decimate_mod.ratio = decimate_value

    return decimate_mod

def simplify_curve_proxy(curve_obj, ratio):
    """Reduce a curve proxy's resolution to approximate the given ratio.

    Curves can't take a decimate modifier, so we lower the preview/render
    resolution and bevel resolution instead - the curve-equivalent of decimating.
    """
    if not curve_obj or curve_obj.type != 'CURVE' or not curve_obj.data:
        return

    data = curve_obj.data

    # Per-spline preview resolution
    for spline in data.splines:
        spline.resolution_u = max(1, int(round(spline.resolution_u * ratio)))

    # Object-level resolution and bevel geometry density
    data.resolution_u = max(1, int(round(data.resolution_u * ratio)))
    if data.bevel_resolution:
        data.bevel_resolution = max(0, int(round(data.bevel_resolution * ratio)))

def apply_proxy_reduction(proxy_obj, complexity_source, settings):
    """Apply the configured reduction (decimate for mesh, resolution for curve).

    complexity_source is the object used to compute the AUTO ratio - normally
    the final/original object (so live subsurf is accounted for), or the proxy
    itself when the geometry has already been baked (realized instances).
    """
    if not proxy_obj:
        return

    if settings.decimate_mode == 'AUTO':
        ratio = calculate_auto_decimate(
            complexity_source,
            settings.auto_min_decimate_value,
            settings.auto_max_decimate_value,
        )
    else:
        ratio = settings.manual_decimate_value

    # None means "too simple to reduce" - leave the proxy as-is
    if ratio is None:
        return

    if proxy_obj.type == 'MESH':
        add_decimate_modifier(proxy_obj, ratio)
    elif proxy_obj.type == 'CURVE':
        simplify_curve_proxy(proxy_obj, ratio)

def apply_decimate_modifier(obj):
    """Apply (bake) the decimate modifier(s) on a mesh proxy object.

    Uses a context override instead of selecting/activating the object, so it
    works even while the proxy collection is hidden (the normal toggle state)
    and doesn't disturb the user's current selection.
    """
    if not obj or not obj.data or obj.type != 'MESH':
        return False

    # Find decimate modifiers
    decimate_modifiers = [mod for mod in obj.modifiers if mod.type == 'DECIMATE']

    if not decimate_modifiers:
        return False

    applied_any = False
    for modifier in decimate_modifiers:
        try:
            with bpy.context.temp_override(
                object=obj,
                active_object=obj,
                selected_objects=[obj],
                selected_editable_objects=[obj],
            ):
                bpy.ops.object.modifier_apply(modifier=modifier.name)
            applied_any = True
        except (RuntimeError, ReferenceError):
            # Modifier can't be applied in the current context; skip it
            continue

    return applied_any

def get_proxy_objects_in_collection(collection):
    """Get all proxy objects in a collection and its children.

    Every mesh/curve inside the proxy master collection is a proxy by location,
    so identification no longer depends on a hardcoded name affix.
    """
    proxy_objects = []

    # Add proxy objects from current collection
    for obj in collection.objects:
        if obj and obj.name in bpy.data.objects and obj.type in ['MESH', 'CURVE']:
            proxy_objects.append(obj)

    # Recursively add from children
    for child_col in collection.children:
        proxy_objects.extend(get_proxy_objects_in_collection(child_col))

    return proxy_objects

def is_instancer(obj):
    """True if the object instances other geometry (collection, or dupli verts/faces)"""
    if not obj:
        return False
    if obj.instance_type == 'COLLECTION' and obj.instance_collection is not None:
        return True
    if obj.instance_type in {'VERTS', 'FACES'}:
        return True
    return False

def realize_instances_to_proxy(instancer_obj, proxy_collection, base_name):
    """Bake an instancer's instances into real, independent proxy meshes.

    Reads the evaluated depsgraph so collection instances and vertex/face
    instances become real mesh objects (fully applied geometry) placed at their
    world positions, then links them into the proxy collection. The instancer
    and the collection it references must be enabled/visible in the view layer
    for their instances to appear here. Returns the list of created objects.
    """
    created = []
    depsgraph = bpy.context.evaluated_depsgraph_get()

    index = 0
    for inst in depsgraph.object_instances:
        if not inst.is_instance:
            continue

        parent = inst.parent
        # Only realize instances generated by THIS instancer
        if parent is None or parent.original != instancer_obj:
            continue

        src = inst.object
        if src is None or src.type not in {'MESH', 'CURVE', 'SURFACE', 'FONT'}:
            continue

        try:
            # new_from_object bakes the evaluated (modifier-applied) geometry
            new_mesh = bpy.data.meshes.new_from_object(src)
        except Exception:
            continue

        if new_mesh is None:
            continue

        new_obj = bpy.data.objects.new(f"{base_name}_{index}", new_mesh)
        new_obj.matrix_world = inst.matrix_world.copy()
        proxy_collection.objects.link(new_obj)
        created.append(new_obj)
        index += 1

    return created

def process_single_object(obj, settings, proxy_cache=None):
    """Process a single object to create its proxy.

    Returns one of: 'created', 'updated', 'skipped', 'failed'. When
    settings.update_existing is off, an object that already has a proxy
    (matched by its affixed name inside the Proxy collection) is 'skipped'.

    proxy_cache is a reference-keyed {final_collection: proxy_collection} dict
    shared across a whole generation run so proxy collections are created only
    once. A fresh dict is used when called standalone.
    """
    if proxy_cache is None:
        proxy_cache = {}

    # Validate collections first
    is_valid, error_msg = validate_collections(settings)
    if not is_valid:
        return 'failed'

    # Check if object still exists
    if not obj or obj.name not in bpy.data.objects:
        return 'failed'

    final_master_col = settings.final_master_collection
    proxy_master_col = settings.proxy_master_collection
    update_existing = settings.update_existing

    # Find object's collection path
    collection_path = find_object_collection_path(obj, final_master_col)
    if not collection_path:
        return 'failed'

    # Resolve this object's target proxy collection, creating the mirrored
    # structure once (cached by reference to avoid duplicate collections)
    proxy_collection = resolve_proxy_collection(
        collection_path, proxy_master_col, settings, proxy_cache
    )

    if not proxy_collection:
        return 'failed'

    # Instancer objects (collection instances / dupli verts-faces): make the
    # instances real so they become regular proxy meshes like everything else.
    if is_instancer(obj):
        base_name = build_proxy_name(f"{obj.name}_inst", settings, 'OBJECT')

        existing_realized = [o for o in proxy_collection.objects
                             if o.name.startswith(base_name + "_")]

        if existing_realized and not update_existing:
            instancer_status = 'skipped'
        else:
            # Clear previously realized instances (scoped to the proxy
            # collection so an original is never at risk), then rebuild.
            for existing in existing_realized:
                bpy.data.objects.remove(existing, do_unlink=True)

            realized = realize_instances_to_proxy(obj, proxy_collection, base_name)
            for real_obj in realized:
                remove_specific_modifiers(real_obj)
                # Geometry is already baked, so compute the auto ratio from itself
                apply_proxy_reduction(real_obj, real_obj, settings)

            instancer_status = 'updated' if existing_realized else 'created'

        # Collection instancers are empties with no geometry of their own.
        # Mesh/curve instancers (dupli verts/faces) fall through so the base
        # object is also proxied like a normal mesh.
        if obj.type not in ['MESH', 'CURVE']:
            return instancer_status

    # Resolve any existing proxy. Only treat the name match as a proxy if it is
    # actually inside the proxy master collection - never the original, which
    # could share the name when the object affix is disabled.
    proxy_name = build_proxy_name(obj.name, settings, 'OBJECT')
    existing_proxy = None
    if proxy_name in bpy.data.objects:
        candidate = bpy.data.objects[proxy_name]
        if is_object_in_collection_tree(candidate, proxy_master_col):
            existing_proxy = candidate

    # Leave existing proxies untouched unless the user opted into updating
    if existing_proxy and not update_existing:
        return 'skipped'

    if existing_proxy:
        bpy.data.objects.remove(existing_proxy, do_unlink=True)

    # Create new proxy
    proxy_obj = duplicate_object_to_proxy(obj, proxy_collection)
    if not proxy_obj:
        return 'failed'

    proxy_obj.name = proxy_name

    # Remove specific modifiers
    remove_specific_modifiers(proxy_obj)

    # Reduce geometry (decimate for mesh, resolution for curve)
    apply_proxy_reduction(proxy_obj, obj, settings)

    return 'updated' if existing_proxy else 'created'

def get_all_objects_in_collection(collection):
    """Get all objects in a collection and its children"""
    all_objects = set()
    
    # Add objects from current collection, filtering out invalid references
    for obj in collection.objects:
        if obj and obj.name in bpy.data.objects:
            all_objects.add(obj)
    
    # Recursively add from children
    for child_col in collection.children:
        all_objects.update(get_all_objects_in_collection(child_col))
    
    return all_objects

def ensure_final_visibility(settings):
    """Ensure final collection is visible and proxy is hidden"""
    final_col = settings.final_master_collection
    proxy_col = settings.proxy_master_collection
    
    # Store original states
    original_final_hidden = final_col.hide_viewport
    original_proxy_hidden = proxy_col.hide_viewport
    
    # Make final visible, proxy hidden
    final_col.hide_viewport = False
    proxy_col.hide_viewport = True
    
    return original_final_hidden, original_proxy_hidden

def restore_visibility(settings, original_final_hidden, original_proxy_hidden):
    """Restore original visibility states"""
    settings.final_master_collection.hide_viewport = original_final_hidden
    settings.proxy_master_collection.hide_viewport = original_proxy_hidden

def collect_supported_objects(collection, excluded_names=None):
    """Recursively collect supported objects (mesh, curve, and instancers).

    Sub-collections whose name is in excluded_names (unchecked in the Advanced
    panel) are skipped entirely, along with everything nested inside them.
    """
    if excluded_names is None:
        excluded_names = set()

    objects = []

    # Add supported objects from current collection, filtering out invalid references
    for obj in collection.objects:
        if not obj or obj.name not in bpy.data.objects:
            continue
        if obj.type in ['MESH', 'CURVE'] or is_instancer(obj):
            objects.append(obj)

    # Recursively collect from children, skipping excluded sub-collections
    for child_col in collection.children:
        if child_col.name in excluded_names:
            continue
        objects.extend(collect_supported_objects(child_col, excluded_names))

    return objects

class ProxyOperatorMixin:
    """Mixin class for common proxy operator functionality"""
    
    _timer = None
    _objects_to_process = []
    _current_index = 0
    _total_objects = 0
    _processed_count = 0
    _skipped_count = 0
    _proxy_cache = None
    _settings = None

    def _result_message(self):
        msg = f"Generated {self._processed_count} proxy objects"
        if self._skipped_count:
            msg += f" ({self._skipped_count} skipped, already existed)"
        return msg

    def modal(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC'}:
            self.cancel(context)
            self.report({'INFO'}, f"Cancelled! {self._result_message()}")
            return {'CANCELLED'}
        
        if event.type == 'TIMER':
            if self._current_index < len(self._objects_to_process):
                obj = self._objects_to_process[self._current_index]
                
                # Update progress (area may be None if the cursor left the viewport)
                progress = (self._current_index / self._total_objects) * 100
                if context.area:
                    context.area.header_text_set(
                        f"Processing proxy {self._current_index + 1}/{self._total_objects} ({progress:.1f}%) - ESC to cancel"
                    )

                # Process one object (with error handling)
                try:
                    status = process_single_object(obj, self._settings, self._proxy_cache)
                    if status in ('created', 'updated'):
                        self._processed_count += 1
                    elif status == 'skipped':
                        self._skipped_count += 1
                except ReferenceError:
                    # Skip objects that have been removed
                    pass

                self._current_index += 1
                if context.area:
                    context.area.tag_redraw()

                return {'PASS_THROUGH'}
            else:
                # Finished
                self.cancel(context)
                self.report({'INFO'}, self._result_message())
                return {'FINISHED'}
        
        return {'PASS_THROUGH'}
    
    def start_modal_operation(self, context, objects, settings):
        """Start the modal operation"""
        # Validate collections before starting
        is_valid, error_msg = validate_collections(settings)
        if not is_valid:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        
        # Filter out invalid objects
        valid_objects = [obj for obj in objects if obj and obj.name in bpy.data.objects]
        
        self._objects_to_process = valid_objects
        self._total_objects = len(valid_objects)
        self._current_index = 0
        self._processed_count = 0
        self._skipped_count = 0
        self._proxy_cache = {}
        self._settings = settings
        
        if self._total_objects == 0:
            self.report({'WARNING'}, "No valid objects to process")
            return {'CANCELLED'}
        
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.01, window=context.window)
        wm.modal_handler_add(self)
        
        return {'RUNNING_MODAL'}
    
    def cancel(self, context):
        wm = context.window_manager
        if self._timer:
            wm.event_timer_remove(self._timer)
            self._timer = None
        if context.area:
            context.area.header_text_set(None)

class MESH_OT_generate_proxy_all(Operator, ProxyOperatorMixin):
    bl_idname = "mesh.generate_proxy_all"
    bl_label = "Build All"
    bl_description = "Generate proxy for all objects in the final master collection"
    bl_options = {'REGISTER', 'UNDO'}
    
    def draw(self, context):
        """Draw the confirmation dialog"""
        layout = self.layout
        settings = context.scene.proxy_settings
        
        # Count objects to be processed
        objects = collect_supported_objects(settings.final_master_collection, get_excluded_collection_names(settings))
        object_count = len(objects)
        
        layout.label(text=f"Generate proxy for {object_count} objects?", icon='QUESTION')
    
    def invoke(self, context, event):
        """Show confirmation dialog before processing all objects"""
        settings = context.scene.proxy_settings
        
        # Validate collections
        is_valid, error_msg = validate_collections(settings)
        if not is_valid:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        
        # Count objects to be processed
        objects = collect_supported_objects(settings.final_master_collection, get_excluded_collection_names(settings))
        object_count = len(objects)
        
        if object_count == 0:
            self.report({'WARNING'}, "No objects found in final master collection")
            return {'CANCELLED'}
        
        # Show confirmation dialog at cursor position
        return context.window_manager.invoke_props_dialog(self, width=300)
    
    def execute(self, context):
        settings = context.scene.proxy_settings
        
        # Validate collections
        is_valid, error_msg = validate_collections(settings)
        if not is_valid:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        
        # Ensure final collection is visible for duplication
        original_final_hidden, original_proxy_hidden = ensure_final_visibility(settings)
        
        try:
            objects = collect_supported_objects(settings.final_master_collection, get_excluded_collection_names(settings))
            
            if not objects:
                self.report({'WARNING'}, "No objects found in final master collection")
                return {'CANCELLED'}
            
            result = self.start_modal_operation(context, objects, settings)
            
            # Store visibility states for restoration after modal operation
            self._original_final_hidden = original_final_hidden
            self._original_proxy_hidden = original_proxy_hidden
            
            return result
            
        except Exception as e:
            # Restore visibility if something goes wrong
            restore_visibility(settings, original_final_hidden, original_proxy_hidden)
            raise e
    
    def cancel(self, context):
        # Restore original visibility when operation finishes/cancels
        if hasattr(self, '_original_final_hidden') and hasattr(self, '_original_proxy_hidden'):
            settings = context.scene.proxy_settings
            restore_visibility(settings, self._original_final_hidden, self._original_proxy_hidden)
        
        super().cancel(context)

class MESH_OT_generate_proxy_selected(Operator):
    bl_idname = "mesh.generate_proxy_selected"
    bl_label = "Build Selected"
    bl_description = "Generate proxy for selected objects"
    bl_options = {'REGISTER', 'UNDO'}
    
    def execute(self, context):
        settings = context.scene.proxy_settings
        
        # Validate collections
        is_valid, error_msg = validate_collections(settings)
        if not is_valid:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        
        selected_objects = [obj for obj in context.selected_objects
                             if obj.type in ['MESH', 'CURVE'] or is_instancer(obj)]

        if not selected_objects:
            self.report({'WARNING'}, "No objects selected")
            return {'CANCELLED'}
        
        # Ensure final collection is visible for duplication
        original_final_hidden, original_proxy_hidden = ensure_final_visibility(settings)
        
        try:
            generated_count = 0
            skipped_count = 0
            proxy_cache = {}
            for obj in selected_objects:
                try:
                    status = process_single_object(obj, settings, proxy_cache)
                    if status in ('created', 'updated'):
                        generated_count += 1
                    elif status == 'skipped':
                        skipped_count += 1
                except ReferenceError:
                    # Skip objects that have been removed
                    continue

            msg = f"Generated {generated_count} proxy objects"
            if skipped_count:
                msg += f" ({skipped_count} skipped, already existed)"
            self.report({'INFO'}, msg)
            return {'FINISHED'}

        finally:
            # Always restore original visibility
            restore_visibility(settings, original_final_hidden, original_proxy_hidden)

class MESH_OT_apply_decimate_all(Operator):
    bl_idname = "mesh.apply_decimate_all"
    bl_label = "Apply All"
    bl_description = "Apply decimate modifier to all proxy objects"
    bl_options = {'REGISTER', 'UNDO'}
    
    def draw(self, context):
        """Draw the confirmation dialog"""
        layout = self.layout
        settings = context.scene.proxy_settings
        
        # Count proxy objects to be processed
        if settings.proxy_master_collection:
            proxy_objects = get_proxy_objects_in_collection(settings.proxy_master_collection)
            object_count = len(proxy_objects)
        else:
            object_count = 0
        
        layout.label(text=f"Apply decimate to {object_count} proxy objects?", icon='QUESTION')
    
    def invoke(self, context, event):
        """Show confirmation dialog before applying to all proxy objects"""
        settings = context.scene.proxy_settings
        
        # Validate collections
        is_valid, error_msg = validate_collections(settings)
        if not is_valid:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        
        # Count proxy objects to be processed
        proxy_objects = get_proxy_objects_in_collection(settings.proxy_master_collection)
        object_count = len(proxy_objects)
        
        if object_count == 0:
            self.report({'WARNING'}, "No proxy objects found in proxy master collection")
            return {'CANCELLED'}
        
        # Show confirmation dialog
        return context.window_manager.invoke_props_dialog(self, width=350)
    
    def execute(self, context):
        settings = context.scene.proxy_settings
        
        # Validate collections
        is_valid, error_msg = validate_collections(settings)
        if not is_valid:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        
        proxy_objects = get_proxy_objects_in_collection(settings.proxy_master_collection)
        
        if not proxy_objects:
            self.report({'WARNING'}, "No proxy objects found in proxy master collection")
            return {'CANCELLED'}
        
        applied_count = 0
        for obj in proxy_objects:
            try:
                if apply_decimate_modifier(obj):
                    applied_count += 1
            except Exception:
                # Skip objects that cause errors
                continue
        
        self.report({'INFO'}, f"Applied decimate to {applied_count} proxy objects")
        return {'FINISHED'}

class MESH_OT_apply_decimate_selected(Operator):
    bl_idname = "mesh.apply_decimate_selected"
    bl_label = "Apply Selected"
    bl_description = "Apply decimate modifier to selected proxy objects"
    bl_options = {'REGISTER', 'UNDO'}
    
    def execute(self, context):
        settings = context.scene.proxy_settings
        selected_objects = [obj for obj in context.selected_objects
                            if is_proxy_object(obj, settings)]

        if not selected_objects:
            self.report({'WARNING'}, "No proxy objects selected")
            return {'CANCELLED'}
        
        applied_count = 0
        for obj in selected_objects:
            try:
                if apply_decimate_modifier(obj):
                    applied_count += 1
            except Exception:
                # Skip objects that cause errors
                continue
        
        self.report({'INFO'}, f"Applied decimate to {applied_count} selected proxy objects")
        return {'FINISHED'}

class MESH_OT_toggle_proxy_all(Operator):
    bl_idname = "mesh.toggle_proxy_all"
    bl_label = "Toggle Proxy All"
    bl_options = {'REGISTER', 'UNDO'}
    
    def execute(self, context):
        settings = context.scene.proxy_settings
        
        # Validate collections
        is_valid, error_msg = validate_collections(settings)
        if not is_valid:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        
        final_col = settings.final_master_collection
        proxy_col = settings.proxy_master_collection
        
        show_proxy = not final_col.hide_viewport
        final_col.hide_viewport = show_proxy
        proxy_col.hide_viewport = not show_proxy
        
        mode = "proxy" if show_proxy else "final"
        self.report({'INFO'}, f"Switched to {mode} visibility")
        return {'FINISHED'}

class MESH_OT_refresh_collection_filter(Operator):
    bl_idname = "mesh.refresh_collection_filter"
    bl_label = "Refresh"
    bl_description = "Rescan the Final master collection for sub-collections"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.proxy_settings
        if not settings.final_master_collection:
            self.report({'WARNING'}, "No Final master collection selected")
            return {'CANCELLED'}

        sync_collection_filter(settings)
        self.report({'INFO'}, f"Found {len(settings.collection_filter)} sub-collections")
        return {'FINISHED'}

class MESH_OT_set_collection_filter(Operator):
    bl_idname = "mesh.set_collection_filter"
    bl_label = "Set All"
    bl_description = "Check or uncheck every sub-collection"
    bl_options = {'REGISTER', 'UNDO'}

    include: BoolProperty(default=True)

    def execute(self, context):
        settings = context.scene.proxy_settings
        for item in settings.collection_filter:
            item.include = self.include
        return {'FINISHED'}

class MESH_PT_proxy_panel(Panel):
    bl_label = "QuickProxy"
    bl_idname = "MESH_PT_proxy_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "QuickProxy"
    
    def draw(self, context):
        layout = self.layout
        settings = context.scene.proxy_settings
        
        # Master collection assignment
        box = layout.box()
        box.label(text="Collections:", icon='OUTLINER_COLLECTION')
        
        # Use split layout with smaller label factor for more compact collection selection
        split = box.split(factor=0.2, align=True)
        split.label(text="Final:")
        split.prop(settings, "final_master_collection", text="", icon='MESH_DATA')
        
        split = box.split(factor=0.2, align=True)
        split.label(text="Proxy:")
        split.prop(settings, "proxy_master_collection", text="", icon='MESH_DATA')
        
        # Show validation warning if collections are invalid
        is_valid, error_msg = validate_collections(settings)
        if not is_valid and error_msg:
            warning_box = layout.box()
            warning_box.alert = True
            warning_box.label(text="⚠ " + error_msg, icon='ERROR')

        # Advanced: per-sub-collection include/exclude (collapsible)
        adv_box = layout.box()
        header = adv_box.row(align=True)
        header.prop(
            settings, "show_advanced", text="Advanced",
            icon='TRIA_DOWN' if settings.show_advanced else 'TRIA_RIGHT',
            emboss=False
        )

        if settings.show_advanced:
            if not settings.final_master_collection:
                adv_box.label(text="Pick a Final collection first", icon='INFO')
            else:
                # Quick actions
                action_row = adv_box.row(align=True)
                action_row.operator("mesh.set_collection_filter", text="Check All").include = True
                action_row.operator("mesh.set_collection_filter", text="Uncheck All").include = False
                action_row.operator("mesh.refresh_collection_filter", text="", icon='FILE_REFRESH')

                if len(settings.collection_filter) == 0:
                    adv_box.label(text="No sub-collections found", icon='INFO')
                else:
                    adv_box.label(text="Sub-collections to proxy:")
                    list_col = adv_box.column(align=True)
                    for item in settings.collection_filter:
                        item_row = list_col.row(align=True)
                        # Indent to reflect nesting depth
                        for _ in range(item.depth):
                            item_row.label(text="", icon='BLANK1')
                        item_row.prop(item, "include", text=item.name)

        # Decimate settings
        box = layout.box()
        box.label(text="Settings:", icon='TOOL_SETTINGS')
        
        # Put Mode and Factor/Ratio side by side
        row = box.row(align=True)
        
        # Mode selection (left side)
        split_mode = row.split(factor=0.5, align=True)
        mode_col = split_mode.column(align=True)
        mode_col.label(text="Mode:")
        mode_col.prop(settings, "decimate_mode", text="")
        
        # Factor/Ratio (right side)
        value_col = split_mode.column(align=True)
        if settings.decimate_mode == 'MANUAL':
            value_col.label(text="Ratio:")
            value_col.prop(settings, "manual_decimate_value", text="", slider=True)
        else:
            value_col.label(text="Range:")
            # Create a sub-row for min/max
            range_row = value_col.row(align=True)
            range_row.prop(settings, "auto_min_decimate_value", text="Min")
            range_row.prop(settings, "auto_max_decimate_value", text="Max")

        # Re-pass behaviour
        box.prop(settings, "update_existing", icon='FILE_REFRESH')

        # Naming settings
        name_box = layout.box()
        name_box.label(text="Naming:", icon='SORTALPHA')

        # Affix text + position on one row
        affix_row = name_box.row(align=True)
        affix_row.prop(settings, "affix_mode", text="")
        affix_row.prop(settings, "affix_text", text="")

        # Apply-to toggles
        name_box.label(text="Apply affix to:")
        apply_to_row = name_box.row(align=True)
        apply_to_row.prop(settings, "affix_apply_collections", text="Coll", toggle=True)
        apply_to_row.prop(settings, "affix_apply_subcollections", text="Sub", toggle=True)
        apply_to_row.prop(settings, "affix_apply_objects", text="Objects", toggle=True)

        # Live preview of the resulting names
        preview_src = settings.final_master_collection.name if settings.final_master_collection else "Name"
        col_preview = build_proxy_name(preview_src, settings, 'COLLECTION')
        sub_preview = build_proxy_name("Sub", settings, 'SUBCOLLECTION')
        obj_preview = build_proxy_name("Object", settings, 'OBJECT')
        name_box.label(text=f"e.g. {col_preview} > {sub_preview} / {obj_preview}", icon='INFO')

        layout.separator()

        # Generation buttons - Large and prominent
        col = layout.column(align=True)
        col.scale_y = 1.2
        
        # Disable buttons if collections are invalid
        col.enabled = is_valid
        
        # Show object counts
        try:
            if settings.final_master_collection and is_valid:
                all_objects = collect_supported_objects(settings.final_master_collection, get_excluded_collection_names(settings))
            else:
                all_objects = []

            selected_objects = [obj for obj in context.selected_objects
                                if obj.type in ['MESH', 'CURVE'] or is_instancer(obj)]

            row = col.row(align=True)
            row.operator("mesh.generate_proxy_all", text=f"Build All ({len(all_objects)})")
            row.operator("mesh.generate_proxy_selected", text=f"Build Selected ({len(selected_objects)})")

        except:
            # Fallback if there's an error getting counts
            row = col.row(align=True)
            row.operator("mesh.generate_proxy_all", text="Build All")
            row.operator("mesh.generate_proxy_selected", text="Build Selected")
        
        layout.separator()
        
        # Apply Decimate buttons
        apply_box = layout.box()
        apply_box.label(text="Apply Decimate:", icon='CHECKMARK')
        
        apply_col = apply_box.column(align=True)
        apply_col.enabled = is_valid
        
        # Count proxy objects for display
        try:
            if settings.proxy_master_collection and is_valid:
                proxy_objects = get_proxy_objects_in_collection(settings.proxy_master_collection)
                selected_proxy_objects = [obj for obj in context.selected_objects
                                        if is_proxy_object(obj, settings)]
            else:
                proxy_objects = []
                selected_proxy_objects = []
            
            # Apply buttons with counts
            apply_row = apply_col.row(align=True)
            apply_row.operator("mesh.apply_decimate_all", text=f"Apply All ({len(proxy_objects)})", icon='KEY_WINDOWS')
            apply_row.operator("mesh.apply_decimate_selected", text=f"Apply Selected ({len(selected_proxy_objects)})", icon='RESTRICT_SELECT_OFF')
            
        except:
            # Fallback if there's an error getting counts
            apply_row = apply_col.row(align=True)
            apply_row.operator("mesh.apply_decimate_all", text="Apply All", icon='KEY_WINDOWS')
            apply_row.operator("mesh.apply_decimate_selected", text="Apply Selected", icon='RESTRICT_SELECT_OFF')
        
        layout.separator()
        
        # Toggle button with boolean style and icon
        try:
            if is_valid:
                final_col = settings.final_master_collection
                proxy_col = settings.proxy_master_collection
                
                # Check if we're in proxy mode (final hidden, proxy visible)
                in_proxy_mode = final_col.hide_viewport and not proxy_col.hide_viewport
                
                # Create toggle button with boolean appearance and icon
                op = layout.operator("mesh.toggle_proxy_all", text="Show Proxy", icon='GHOST_ENABLED', depress=in_proxy_mode)
            else:
                # Disabled fallback when collections aren't set properly
                row = layout.row()
                row.enabled = False
                row.operator("mesh.toggle_proxy_all", text="Show Proxy", icon='GHOST_ENABLED')
        except:
            # Fallback if there's an error
            layout.operator("mesh.toggle_proxy_all", text="Show Proxy", icon='GHOST_ENABLED')

classes = (
    ProxyCollectionItem,
    ProxySettings,
    MESH_OT_generate_proxy_all,
    MESH_OT_generate_proxy_selected,
    MESH_OT_apply_decimate_all,
    MESH_OT_apply_decimate_selected,
    MESH_OT_toggle_proxy_all,
    MESH_OT_refresh_collection_filter,
    MESH_OT_set_collection_filter,
    MESH_PT_proxy_panel,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.proxy_settings = bpy.props.PointerProperty(type=ProxySettings)

def unregister():
    for cls in classes:
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.proxy_settings

if __name__ == "__main__":
    register()