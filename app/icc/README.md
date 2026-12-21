# ICC profiles

Both come from CTAN `support/colorprofiles` (version 20181105): https://ctan.org/tex-archive/support/colorprofiles

## FOGRA39L_coated.icc
- **What it's for:** the CMYK output condition for print PDFs. Offset printing on coated paper, ISO 12647-2:2004 / FOGRA39. It's embedded as the PDF/X-4 OutputIntent and is the target of the sRGB → CMYK conversion.
- **Copyright:** Kai-Uwe Behrmann, Marti Maria, Photogamut, Graeme Gill, ColorSolutions.
- **Licence:** zlib/libpng. Commercial use and redistribution are allowed, provided the origin is not misrepresented.
- **Waiver:** the ICC file was generated from the XML by Peter Selinger, who waived all his rights to it ("This profile is free of known copyright restrictions").

## sRGB.icc
- **What it's for:** the source space of browser colours.
- **Origin:** Argyll Color Management System, copyright (c) 1997–2015 Graeme W. Gill.
- **Licence:** MIT-style. Permission is granted to use, copy, modify and distribute, provided the copyright notice is kept.

When the partner design company provides its press profile, add it here and select it in `app/print_pdf.py`.
