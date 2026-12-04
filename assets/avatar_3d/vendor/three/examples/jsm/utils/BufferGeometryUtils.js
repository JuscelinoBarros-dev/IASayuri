import { BufferGeometry, TrianglesDrawMode, TriangleStripDrawMode, TriangleFanDrawMode } from "/avatar3d/vendor/three/three.module.js";

export function toTrianglesDrawMode(geometry, drawMode) {
  if (drawMode === TrianglesDrawMode || drawMode === undefined) {
    if (geometry.index !== null) {
      console.warn("THREE.toTrianglesDrawMode(): geometry already has an index.");
      return geometry.clone();
    }
    return geometry;
  }

  console.warn("THREE.toTrianglesDrawMode(): converting drawMode", drawMode);
  const index = geometry.index;
  const attributes = geometry.attributes;
  const position = attributes.position;
  if (!position) return geometry;

  const newIndices = [];
  if (drawMode === TriangleStripDrawMode) {
    if (index) {
      for (let i = 0; i < index.count - 2; i++) {
        if (i % 2 === 0) {
          newIndices.push(index.getX(i), index.getX(i + 1), index.getX(i + 2));
        } else {
          newIndices.push(index.getX(i + 1), index.getX(i), index.getX(i + 2));
        }
      }
    } else {
      for (let i = 0; i < position.count - 2; i++) {
        if (i % 2 === 0) {
          newIndices.push(i, i + 1, i + 2);
        } else {
          newIndices.push(i + 1, i, i + 2);
        }
      }
    }
  } else if (drawMode === TriangleFanDrawMode) {
    if (index) {
      for (let i = 1; i < index.count - 1; i++) {
        newIndices.push(index.getX(0), index.getX(i), index.getX(i + 1));
      }
    } else {
      for (let i = 1; i < position.count - 1; i++) {
        newIndices.push(0, i, i + 1);
      }
    }
  }

  const out = geometry.clone();
  out.setIndex(newIndices);
  return out;
}
