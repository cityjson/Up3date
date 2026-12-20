"""Unit tests for Blender material factories without a Blender process."""

from types import SimpleNamespace

import bpy
import pytest

from Up3date.blender.material import (
    BasicMaterialFactory,
    CityObjectTypeMaterialFactory,
    ReuseMaterialFactory,
)
from Up3date.models.geomprimitives import GeometrySemantics, MultiSurface, Semantics


class FakeSocket:
    def __init__(self, default_value=None):
        self.default_value = default_value


class FakeNode:
    def __init__(self, node_type):
        self.type = node_type
        self.inputs = {"Base Color": FakeSocket(), "Surface": FakeSocket()}
        self.outputs = {"BSDF": FakeSocket()}


class FakeNodes(list):
    def new(self, node_type):
        type_names = {
            "ShaderNodeBsdfPrincipled": "BSDF_PRINCIPLED",
            "ShaderNodeOutputMaterial": "OUTPUT_MATERIAL",
        }
        node = FakeNode(type_names.get(node_type, node_type))
        self.append(node)
        return node


class FakeLinks:
    def __init__(self):
        self.links = []

    def new(self, output, input):
        self.links.append((output, input))


class FakeNodeTree:
    def __init__(self, empty=False):
        self.nodes = FakeNodes()
        self.links = FakeLinks()
        if not empty:
            self.nodes.append(FakeNode("BSDF_PRINCIPLED"))
            self.nodes.append(FakeNode("OUTPUT_MATERIAL"))


class FakeMaterial(dict):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.diffuse_color = None
        self.node_tree = FakeNodeTree()
        self.use_nodes = True


class LegacyFakeMaterial(FakeMaterial):
    def __init__(self, name):
        super().__init__(name)
        self._node_tree = None

    @property
    def node_tree(self):
        return self._node_tree

    @node_tree.setter
    def node_tree(self, value):
        self._node_tree = value

    @property
    def use_nodes(self):
        return self._node_tree is not None

    @use_nodes.setter
    def use_nodes(self, value):
        if value and self._node_tree is None:
            self._node_tree = FakeNodeTree()


def _base_color(material):
    bsdf = next(
        node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"
    )
    return bsdf.inputs["Base Color"].default_value


class MaterialStore(list):
    def new(self, name):
        material = FakeMaterial(name)
        self.append(material)
        return material

    def __contains__(self, value):
        if isinstance(value, str):
            return any(material.name == value for material in self)
        return super().__contains__(value)

    def __getitem__(self, value):
        if isinstance(value, str):
            return next(material for material in self if material.name == value)
        return super().__getitem__(value)


@pytest.fixture(autouse=True)
def material_store():
    bpy.data.materials = MaterialStore()
    return bpy.data.materials


def test_basic_material_factory_creates_surface_material():
    factory = BasicMaterialFactory()
    surface = Semantics(type="RoofSurface", extra={"slope": 30})

    material = factory.get_material(surface)

    assert material.name == "RoofSurface"
    assert material["type"] == "RoofSurface"
    assert material["slope"] == 30
    assert material.diffuse_color == (0.9, 0.057, 0.086, 1.0)
    assert _base_color(material) == (0.9, 0.057, 0.086, 1.0)
    assert factory.get_surface_color("UnknownSurface") == factory.default_color


def test_basic_material_factory_flattens_semantic_values():
    geometry = MultiSurface(
        lod="2",
        semantics=GeometrySemantics(
            surfaces=[Semantics(type="WallSurface"), Semantics(type="RoofSurface")],
            values=[[0, 1]],
        ),
    )

    materials, values = BasicMaterialFactory().get_materials(geometry=geometry)

    assert [material.name for material in materials] == [
        "WallSurface",
        "RoofSurface",
    ]
    assert values == [0, 1]
    assert BasicMaterialFactory().get_materials() == ([], [])


def test_reuse_material_factory_reuses_matching_material(material_store):
    existing = material_store.new("WallSurface.001")
    existing["type"] = "WallSurface"
    factory = ReuseMaterialFactory()

    assert factory.get_material(Semantics(type="WallSurface")) is existing
    assert not factory.check_material(existing, Semantics(type="RoofSurface"))


def test_reuse_material_factory_rejects_untagged_blender_material(material_store):
    existing = material_store.new("WallSurface")

    material = ReuseMaterialFactory().get_material(Semantics(type="WallSurface"))

    assert material is not existing
    assert material["type"] == "WallSurface"


def test_reuse_material_factory_creates_material_without_match(material_store):
    material = ReuseMaterialFactory().get_material(Semantics(type="GroundSurface"))

    assert material.name == "GroundSurface"
    assert material in material_store
    assert material["type"] == "GroundSurface"


def test_city_object_type_material_factory_reuses_type_material(material_store):
    factory = CityObjectTypeMaterialFactory()
    existing = material_store.new("Building")

    assert factory.get_material("Building") is existing
    road = factory.get_material("Road")
    assert road.diffuse_color == (0.4, 0.4, 0.4, 1.0)
    assert _base_color(road) == (0.4, 0.4, 0.4, 1.0)
    assert factory.get_type_color("UnknownType") == factory.default_color
    assert factory.get_materials(city_object=SimpleNamespace(type="Road")) == (
        [road],
        [],
    )
    assert factory.get_materials() == ([], [])


def test_material_creation_adds_principled_bsdf_when_missing(material_store):
    def new_empty(name):
        material = FakeMaterial(name)
        material.node_tree = FakeNodeTree(empty=True)
        material_store.append(material)
        return material

    material_store.new = new_empty
    color = (0.4, 0.4, 0.4, 1.0)

    material = CityObjectTypeMaterialFactory.create_material("Road", color)

    assert [node.type for node in material.node_tree.nodes] == [
        "BSDF_PRINCIPLED",
        "OUTPUT_MATERIAL",
    ]
    assert len(material.node_tree.links.links) == 1
    assert material.diffuse_color == color
    assert _base_color(material) == color


def test_material_creation_enables_nodes_for_legacy_material(material_store):
    def new_legacy(name):
        material = LegacyFakeMaterial(name)
        material_store.append(material)
        return material

    material_store.new = new_legacy
    color = (0.4, 0.4, 0.4, 1.0)

    material = CityObjectTypeMaterialFactory.create_material("Road", color)

    assert material.use_nodes
    assert material.node_tree is not None
    assert material.diffuse_color == color
    assert _base_color(material) == color
