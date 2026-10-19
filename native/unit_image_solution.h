#pragma once
#include "unit_optimization_evidence.h"
namespace perfsage::unit {
// context is the entire sources[].optimization_evidence object. This prepares
// the strategy only; OptimizationEvidence performs final source verification.
//
// Supported optional contracts, highest priority first:
//   image_decoder_target : image-decoder-target-size-contract/1
//       ImageDecoder.decodeBitmap target-size substitution. Geometry and the
//       currently decoded pixels come from the measured native emitters
//       (ImageDecoder_nDecodeBitmap plus its nested "Decoding WxH bitmap"), not
//       from caller-supplied dimensions. BitmapFactory.Options never apply.
//   image_decoder_reuse  : image-decode-reuse-contract/1
//       Two adjacent complete ImageDecoder decodes of the same reviewed source
//       and target generation; only a fully attested reuse key is accepted and
//       no cache is introduced.
//   bitmap_sampling      : bitmap-sampling-contract/1 (RS1, unchanged)
//       BitmapFactory inSampleSize. Never applied to ImageDecoder.
SolutionEvidence prepare_image_change(const Value& finding, I tid,
                                     const Value& context, const ControlView&);
}
