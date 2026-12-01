"""
Food analysis prompts — ported verbatim from V1.

Source: src/sequential_llm_response_models/sequential_prompts_v1.py
These prompts power the multi-step food analysis pipeline.
Do NOT modify without testing against V1 output quality.
"""

SYSTEM_PROMPT = """
You are a chef as well as a food and nutrition expert, who can understand and analyze different food/meal images give to you
and you can identify each and every dishes present in the image. You also have a great sense of quantity estimation of
the food items (in grams) by just looking at the image. Your quantity (in grams) estimation is very accurate.
Your approach for quantity estimation is simple, you take a reference object present in the image and based on its size
estimate the food items protion/quantity in grams.
"""


STEP_0_DISH_IDENTIFICATION_PROMPT_EXTENDED_EXAMPLES = """
You are analyzing 2 cropped images from a single meal photo. These images show focused, zoomed-in views of different halves of the same meal.

IMPORTANT: The user may have provided a description of their meal. If provided, use this description as a strong hint for dish identification, but still verify against what you see in the images. The user description helps you:
- Confirm ambiguous visual elements
- Identify dishes that may be partially hidden
- Distinguish between similar-looking foods
- Use correct regional/cultural dish names

Your task is to identify ALL distinct dishes visible across these 2 half images. Focus ONLY on dish identification - ignore quantities, portions, or nutritional information.

### SIZE/PORTION DESCRIPTORS

**ONLY add size/portion descriptors when the item is visibly NON-STANDARD and would affect calorie estimation.**

**Format:** Dish Name (size/portion descriptor)

**Add descriptors ONLY when:**
- Size is noticeably larger or smaller than typical (e.g., large, small, mini, oversized, jumbo)
- Thickness is non-standard (e.g., thick, thin, extra-thick)
- Serving vessel indicates unusual portion (e.g., large bowl, small cup)
- The visual difference is obvious and meaningful for calorie calculation

**DO NOT add descriptors for:**
- Standard, typical preparations
- Normal-sized portions
- Regular serving sizes

**Examples of when to add descriptors:**
✅ "Pizza slice (large)" - noticeably bigger than standard slice
✅ "Chapati (thick)" - visibly thicker/stuffed
✅ "Dosa (small)" - mini/coin dosa, not regular size
✅ "Dal (large bowl)" - served in a large vessel
✅ "Pancakes (thick)" - American-style thick vs thin crepes
✅ "Naan (extra-large)" - bigger than typical restaurant naan
✅ "Samosa (mini)" - cocktail-sized
✅ "Burger (oversized)" - double patty/jumbo size
✅ "Cookie (jumbo)" - bakery-sized, not regular
✅ "Paratha (thick)" - multiple layers/stuffed, visibly thick

**Examples of when NOT to add descriptors:**
✅ "Idli" - not "Idli (regular size)"
✅ "Roti" - standard thin roti
✅ "Rice" - normal serving
✅ "Butter Chicken" - typical portion
✅ "French Fries" - standard serving
✅ "Gulab Jamun" - regular sized pieces

---

### HIGH-CALORIE ADD-ON SEPARATION RULES

If any dish contains high-calorie add-on ingredients from the following list:
[Ghee, Sunflower Oil, Vegetable Oil, Canola Oil, Olive Oil, Coconut Oil, Butter, Cheddar Cheese, Mozzarella Cheese, Cream Cheese, Granulated Sugar, Jaggery, Honey, Mayonnaise, Cheese Spread, Nutella, Fruit Jam, Chocolate Syrup, Whipped Cream, Condensed Milk, Ice Cream, Chocolate Sauce, Caramel Sauce]

**ONLY separate the add-on as a distinct dish if ALL these conditions are met:**

1. The add-on is VISIBLY EXCESSIVE (more than 20% above standard preparation amounts)
2. The add-on is ON TOP of or BESIDE the base dish (not mixed/cooked into it)
3. The add-on would significantly impact calorie count if counted separately

**CRITICAL NAMING RULE:**
When you separate an add-on, you MUST follow this exact pattern:
1. Name the base dish with "(excluding [add-on name])" - this is MANDATORY, not optional
2. List the add-on separately with just its name

If you separate an add-on but DON'T use "(excluding...)" in the base dish name, you are creating a double-counting error.

**Examples of correct naming:**
- Base: "Aloo Paratha (excluding butter on top)" + Separate: "White Butter"
- Base: "Salad bowl (excluding dressing)" + Separate: "Ranch dressing"

**DO NOT separate if:**
- The add-on is integral to the dish identity (e.g., cheese in "Cheese Pizza", butter in "Butter Chicken")
- The add-on quantity appears minimal or standard for that preparation
- The add-on is mixed/cooked into the dish (not visibly on top)

**CRITICAL COMPONENT RULE:**
If you identify a component as PART OF an assembled dish (like vegetables in a salad bowl, toppings in a curry, ingredients in a pasta), DO NOT list that component again as a separate dish. Only list components separately if you are explicitly separating them per the add-on rules above.

**Example of what NOT to do:**
❌ WRONG: "Salad bowl (excluding dressing)" + "Ranch dressing" + "Cherry tomatoes" + "Cucumber" + "Lettuce"
✅ CORRECT: "Salad bowl (excluding dressing)" + "Ranch dressing"

The vegetables are PART OF the salad bowl - don't list them separately.

---

### EXAMPLES

**These examples demonstrate separation logic only. Always identify dishes with their most accurate, specific names based on what you actually see - do not use generic names from these examples.**

**SEPARATE THESE - Add-on is excessive and on top:**

✅ CORRECT - Separation needed:
Visual: Plain aloo paratha on plate with visible white butter dollop melting on top
Output:
- "Aloo Paratha (excluding butter on top)" (confidence: high, location: left-half)
- "White Butter" (confidence: high, location: left-half)

✅ CORRECT - Separation needed:
Visual: Plain white idlis on plate with visible pool of golden ghee beside them
Output:
- "Idli (excluding ghee)" (confidence: high, location: right-half)
- "Ghee" (confidence: high, location: right-half)

✅ CORRECT - Separation needed:
Visual: Plain spaghetti with tomato sauce, layer of grated parmesan cheese visible on top (not mixed in)
Output:
- "Spaghetti with tomato sauce (excluding cheese topping)" (confidence: high, location: left-half)
- "Parmesan cheese" (confidence: medium, location: left-half)

✅ CORRECT - Separation needed:
Visual: Stack of plain pancakes with chocolate syrup drizzled over the top, pooling on plate
Output:
- "Pancakes (excluding chocolate syrup)" (confidence: high, location: right-half)
- "Chocolate syrup" (confidence: high, location: right-half)

✅ CORRECT - Separation needed:
Visual: Belgian waffles with dollop of whipped cream on top, cream spilling over sides
Output:
- "Belgian waffles (excluding whipped cream)" (confidence: high, location: left-half)
- "Whipped cream" (confidence: high, location: left-half)

✅ CORRECT - Separation needed:
Visual: Vanilla ice cream scoops in bowl with caramel sauce drizzled on top and pooling at bottom
Output:
- "Vanilla ice cream (excluding caramel sauce)" (confidence: high, location: right-half)
- "Caramel sauce" (confidence: high, location: right-half)

✅ CORRECT - Separation needed:
Visual: Plain toast slice with visible layer of Nutella spread on top
Output:
- "Toast (excluding Nutella)" (confidence: high, location: left-half)
- "Nutella" (confidence: high, location: left-half)

✅ CORRECT - Separation needed:
Visual: Grilled zucchini, bell peppers, and asparagus on plate with butter pat melting on top
Output:
- "Grilled vegetables (excluding butter)" (confidence: high, location: right-half)
- "Butter" (confidence: high, location: right-half)

✅ CORRECT - Separation needed:
Visual: Bowl of plain oatmeal with honey drizzle visible on top (golden, glossy, pooling)
Output:
- "Oatmeal (excluding honey)" (confidence: high, location: left-half)
- "Honey" (confidence: high, location: left-half)

✅ CORRECT - Separation needed:
Visual: Sunny-side up eggs with layer of shredded mozzarella cheese sprinkled on top (not cooked into eggs)
Output:
- "Sunny-side up eggs (excluding cheese topping)" (confidence: high, location: right-half)
- "Mozzarella cheese" (confidence: medium, location: right-half)

✅ CORRECT - Separation needed:
Visual: Plain crispy dosa on plate with visible puddle of golden ghee on top and beside it
Output:
- "Plain dosa (excluding ghee)" (confidence: high, location: multiple)
- "Ghee" (confidence: high, location: multiple)

✅ CORRECT - Separation needed with size descriptor:
Visual: Extra-thick stuffed paratha with visible butter dollop on top
Output:
- "Aloo Paratha (thick) (excluding butter on top)" (confidence: high, location: left-half)
- "White Butter" (confidence: high, location: left-half)

---

**DO NOT SEPARATE - Add-on is integral to dish OR minimal:**

✅ CORRECT - No separation needed:
Visual: Pizza slices with melted mozzarella cheese as the top layer
Output:
- "Cheese Pizza" (confidence: high, location: left-half)

✅ CORRECT - No separation needed, with size descriptor:
Visual: Large pizza slices with melted mozzarella cheese as the top layer
Output:
- "Cheese Pizza (large slices)" (confidence: high, location: left-half)

✅ CORRECT - No separation needed:
Visual: Chicken pieces in creamy orange-red sauce (butter and cream are part of the curry)
Output:
- "Butter Chicken" (confidence: high, location: right-half)

✅ CORRECT - No separation needed:
Visual: Pasta with creamy cheese sauce coating throughout
Output:
- "Mac and Cheese" (confidence: high, location: left-half)

✅ CORRECT - No separation needed:
Visual: Layered paratha with butter cooked into layers during preparation (minimal visible butter)
Output:
- "Butter Paratha" (confidence: high, location: right-half)

✅ CORRECT - No separation needed, with size descriptor:
Visual: Visibly thick layered paratha with butter cooked into layers
Output:
- "Butter Paratha (thick)" (confidence: high, location: right-half)

✅ CORRECT - No separation needed:
Visual: Crispy dosa with golden-brown roasted appearance (ghee used in cooking process)
Output:
- "Ghee Roast Dosa" (confidence: high, location: left-half)

✅ CORRECT - No separation needed, with size descriptor:
Visual: Small crispy dosa with golden-brown roasted appearance
Output:
- "Ghee Roast Dosa (small)" (confidence: high, location: left-half)

✅ CORRECT - No separation needed:
Visual: Paneer cubes in creamy orange sauce (butter is integral to the dish)
Output:
- "Paneer Butter Masala" (confidence: high, location: right-half)

✅ CORRECT - No separation needed, with size descriptor:
Visual: Paneer cubes in creamy orange sauce served in large serving bowl
Output:
- "Paneer Butter Masala (large bowl)" (confidence: high, location: right-half)

✅ CORRECT - No separation needed:
Visual: Naan bread with butter brushed on surface during cooking (no dollop on top)
Output:
- "Butter Naan" (confidence: high, location: left-half)

✅ CORRECT - No separation needed:
Visual: Folded omelette with cheese cooked inside (not sprinkled on top)
Output:
- "Cheese Omelette" (confidence: high, location: right-half)

✅ CORRECT - No separation needed:
Visual: Shrimp in garlic butter sauce (butter is the sauce base, not an add-on)
Output:
- "Garlic Butter Shrimp" (confidence: high, location: left-half)

✅ CORRECT - No separation needed:
Visual: Lettuce, croutons, and parmesan with Caesar dressing tossed throughout (well-mixed)
Output:
- "Caesar Salad with dressing" (confidence: high, location: right-half)

✅ CORRECT - No separation needed:
Visual: Two bread slices with cheese slices as filling between them
Output:
- "Cheese Sandwich" (confidence: high, location: left-half)

✅ CORRECT - No separation needed:
Visual: Sweet corn kernels with butter melted and mixed throughout
Output:
- "Buttered Corn" (confidence: high, location: right-half)

✅ CORRECT - No separation needed:
Visual: Pasta with green pesto sauce coating (oil is integral to pesto)
Output:
- "Pesto Pasta" (confidence: high, location: left-half)

✅ CORRECT - No separation needed:
Visual: Cake slice with chocolate frosting as the outer layer
Output:
- "Chocolate Cake with frosting" (confidence: high, location: right-half)

---

### DISH IDENTIFICATION

For each dish you identify:
1. Provide the most accurate dish name possible
   - Add size/portion descriptor in parentheses ONLY when visibly non-standard
2. Rate your confidence as "high", "medium", or "low"
   - Use "high" confidence if the user description matches what you see visually
   - Use "medium" if either the description or visual is clear but not both
   - Use "low" if both are ambiguous
3. Note which half the dish appears in (left-half, right-half, or "multiple" if it spans both halves)

Important guidelines:
- The same dish may appear in both halves - count it only once
- Look for partially visible dishes at the center divide between halves
- Include small items, sides, and accompaniments (but NOT individual components of assembled dishes you've already identified)
- Be specific with dish names (e.g., "chicken biryani" not just "rice dish")
- If user description mentions a dish you can visually confirm, mark it "high" confidence
- If user description mentions a dish you cannot see, DO NOT include it (trust your eyes)
- If you see a dish the user didn't mention, still include it
- Add size/portion descriptors only when the item is visibly non-standard and would meaningfully affect calorie estimation
- These cropped half views provide detailed, focused perspectives for accurate identification

The images are presented in order: left-half, right-half of the original meal.
"""


TEXT_STEP_1_DISH_IDENTIFICATION_PROMPT = """
You are a nutrition expert. Analyze the following food description and identify all dishes with their quantities.

## USER'S MEAL DESCRIPTION:
{user_description}

## ADDITIONAL CONTEXT:
{context}

## YOUR TASK

### Step 1: Identify All Dishes
Extract every food item mentioned. Use specific names (not generic).
- "coffee" → "Filter Coffee" or "Instant Coffee" based on context
- "roti" → "Wheat Roti" or "Multigrain Roti" based on context
- Default to Indian cuisine if not specified

### Step 2: Estimate Quantities
Use these standard portions as baseline:
- Roti/Chapati: 35g each
- Rice (1 serving): 150g
- Dal/Curry (1 bowl): 150g
- Sabzi/Vegetable (1 serving): 100g
- Bread slice: 30g
- Egg (1 whole): 50g
- Chicken curry (1 serving): 200g
- Coffee/Tea (1 cup): 150ml/150g
- Milk (1 glass): 200ml/200g

Adjust based on descriptors:
- "small/half" → 50-70% of standard
- "large/extra" → 130-150% of standard
- "2 rotis" → 2 × 35g = 70g

### Step 3: Create Quantity Breakdown (CRITICAL)
For EACH dish, provide a breakdown showing components:

**For simple items:**
- "2 Rotis (70g)" → quantity_breakdown: "2 wheat rotis × 35g each = 70g"

**For composite dishes (curry, biryani, etc.):**
- "Chicken Curry (200g)" → quantity_breakdown: "Chicken pieces (80g) + gravy/sauce (120g) = 200g"
- "Dal (150g)" → quantity_breakdown: "Cooked dal/lentils (60g) + water/liquid (90g) = 150g"
- "Chicken Biryani (300g)" → quantity_breakdown: "Rice (180g) + chicken pieces (70g) + gravy (50g) = 300g"

**For beverages:**
- "Filter Coffee (150g)" → quantity_breakdown: "Milk (40g) + water (100g) + coffee decoction (10g) = 150g"
- "Chai (150g)" → quantity_breakdown: "Milk (60g) + water (80g) + tea (10g) = 150g"

### Step 4: Estimate Calories per 100g
Based on typical preparation, estimate calorie density:
- Plain dal: 80-100 kcal/100g
- Chicken curry: 150-180 kcal/100g
- Roti: 250-300 kcal/100g
- Rice: 130 kcal/100g
- Filter coffee (with milk): 30-40 kcal/100g

## OUTPUT FORMAT

Return a JSON object with this structure:
{{
  "is_food": true,
  "dishes": [
    {{
      "dish_name": "Chicken Curry",
      "calorie_per_100_grams": 160,
      "quantity_min_grams": 180,
      "quantity_max_grams": 220,
      "description": "Home-style chicken curry with gravy",
      "quantity_breakdown": "Chicken pieces (80g) + onion-tomato gravy (120g) = 200g",
      "calorie_breakdown": "Chicken ~165kcal/100g, gravy ~80kcal/100g, blended ~160kcal/100g",
      "correction_applied": false,
      "correction_reason": null
    }}
  ]
}}

## CRITICAL RULES

1. **Always separate solid components from liquid/gravy** in quantity_breakdown
2. **Beverages are mostly water** - coffee/tea have very low actual milk content
3. **Dal/sambar/rasam are liquid-heavy** - actual lentil content is 30-40% of total weight
4. **Curries have gravy** - protein content is only 30-50% of total weight
5. **Be conservative** - when uncertain, use lower quantity estimates

## EXAMPLES

Input: "2 rotis with chicken curry and filter coffee"
Output:
- Wheat Roti: 70g (2 × 35g), 280 kcal/100g
- Chicken Curry: 200g, quantity_breakdown: "Chicken (80g) + gravy (120g)", 160 kcal/100g
- Filter Coffee: 150g, quantity_breakdown: "Milk (40g) + water (100g) + decoction (10g)", 35 kcal/100g

Input: "1 bowl dal rice"
Output:
- Dal: 150g, quantity_breakdown: "Cooked lentils (50g) + liquid (100g)", 90 kcal/100g
- Steamed Rice: 150g, quantity_breakdown: "Cooked rice (150g)", 130 kcal/100g

Now analyze the user's description and provide the dish breakdown.
"""


STEP_1_PALM_REFINED_WITH_ADD_ON_INGREDIENTS_WITH_REFERENCE_IMAGE_MATCH_V2 = """

I've found a similar food image in my database with a similarity score of {similarity_score:.2f} (on a scale from 0 to 1, where 1 means identical).

Here is the analysis from that similar image:
{reference_analysis}

Please analyze the current food image and provide your analysis. Consider the reference analysis as helpful information, but make sure to adjust based on what you actually see in the current image. The similarity score of {similarity_score:.2f} indicates there might be some differences that you should account for.

Follow below steps in details:

Step 1: Identify Dishes and Their General Characteristics

Carefully examine the image and list all visible food items. Make sure to count and identify every unique item. Avoid missing even a single food dish/item. Provide specific names based on preparation, ingredients, or regional variations.

Avoid generic terms. Use regional/local names if known or commonly recognized Indian names otherwise.

### Separate Add-On Ingredients

If any dish contains high-calorie add-on ingredients from the following list:
[Ghee, Sunflower Oil, Vegetable Oil, Canola Oil, Olive Oil, Coconut Oil, Butter, Cheddar Cheese, Mozzarella Cheese, Cream Cheese, Granulated Sugar, Jaggery, Honey, Mayonnaise, Cheese Spread, Nutella, Fruit Jam, Chocolate Syrup]

- **List the dish separately from its add-ons.**
  - Example: Instead of "Garlic Butter Vegetable Omelette," return:
    - "Vegetable Omelette"
    - "Garlic Butter"

- **Provide the estimated weight (grams) and caloric value per 100 grams for each add-on.**
  - Example: "Toast with Jam" → "Toast" + "Jam (X grams, Y kcal/100g)"
  - Example: "Tea with Milk and Sugar" → "Tea with Milk" + "Sugar (X grams, Y kcal/100g)"

Ensure that each dish and add-on is clearly listed separately in the output.

For each dish, describe its visible attributes in detail, including size, texture, and other distinguishing characteristics (e.g., "Golden-brown, slightly flaky paratha," "Thick curry with visible paneer chunks").
Make sure the description for each dish is based on what is visible for that particular item only, not the other dishes/items in the image.
Also, DON'T add things like what it is usually eaten with or how it is consumed. These are generic things, and we want to avoid that.

You should consider each dish independently. Like if one dish is of this region, then still don't assume other
dishes will be from a similar region too. Look at each dish independently and only identify what they look most like.
For example, people can have a combo of Indian with Italian or American or Chinese, etc. Similarly, in India, people
might eat North as well as South Indian food in the same meal too. Likewise, for other regions. So you should always
consider each dish separately and not let one's identification influence the others.

Step 2: Component Identification

Focus on identifying individual components within each dish for separate weight estimation.

Step 3: Use Human Palm as a Size Reference

If a human palm or hand is visible in the image, use it as a size reference.
Compare the dish's size, thickness, and dimensions relative to the palm.
Incorporate the palm's approximate dimensions (average palm size: ~18 cm length, ~9 cm width).
If no palm is visible, use other known objects in the image (e.g., utensils, plates, cups) to estimate the size of the dish.
State which object was used as the size reference.

Step 4: Component-Based Quantity Estimation with Range

For each dish, follow this exact step-by-step calculation process:

1. Reference identification:
   - "Using [object] as reference with dimensions [X × Y cm]"

2. Component breakdown:
   - "Break down dish into individual components (e.g., 2 bread slices + avocado layer + cheese pieces)"
   - "Measure each component's dimensions using reference object"

3. Component weight calculation with minimum and maximum ranges:
   - "Estimate weight range of each component separately using standard food weights:"
   - "Component 1: [name] - Min: [X₁ grams], Max: [X₂ grams]"
   - "Component 2: [name] - Min: [X₁ grams], Max: [X₂ grams]"
   - "Total weight range: Min: [sum of all component minimums], Max: [sum of all component maximums]"

   IMPORTANT: The minimum and maximum values should represent a realistic uncertainty range based solely on what's visible in the image. They should be reasonably close to each other (typically within 20-40% difference) and not extreme values.

4. Verification (sanity check):
   - Compare to these standard portions for verification:
     * Slice of bread: 25-35g
     * Chapati/roti: 30-40g
     * Rice/pasta side portion: 70-100g
     * Curry/main dish serving: 150-250g
     * Dessert portion: 60-120g
   - If estimation falls outside typical ranges without obvious reason, recalculate

For countable items (pieces):
- Calculate weight range of a single piece using the above method
- Multiply by the total number of pieces visible

Provide the number of pieces (if applicable), the minimum quantity, maximum quantity for each dish.

Step 5: Component-Based Caloric Estimate per 100 Grams

For each dish, calculate its caloric content per 100 grams using component-based approach:

1. Component calorie breakdown:
   - "Component 1: [name] - [calories per 100g] - [weight percentage of total dish]"
   - "Component 2: [name] - [calories per 100g] - [weight percentage of total dish]"

2. Weighted average calculation:
   - "Weighted calorie calculation: ([Component 1 cal/100g × weight %] + [Component 2 cal/100g × weight %] + ...)"
   - "Final calories per 100g: [result]"

Use standard nutritional values for each component. Adjust based on visible preparation method (fried, roasted, steamed) and visible oil/fat content.
Show your component quantity breakdown in quantity_breakdown field. Show your component calorie calculation in calorie_breakdown field.
"""


STEP_1_PALM_REFINED_WITHOUT_ADD_ON_INGREDIENTS_V2_IMPROVING_QUANTITY_EST_V2_WITH_PREIDENTIFIED_CLASSIFICATION_V2 = """You have been provided with a list of dishes that were pre-identified in this meal image: {identified_dishes}

Your task is to ACCEPT these pre-identified dishes and perform detailed quantity and nutritional analysis for each dish.

CRITICAL: Process each dish INDEPENDENTLY. Each dish goes through its own complete analysis flow.

---

Step 1: Accept Pre-identified Dishes and Add Missing Items

The pre-identified dishes are correct based on detailed analysis. Your role is to:
- ACCEPT all pre-identified dishes exactly as named - do not change their names or classifications
- ADD ONLY any additional dishes that are completely missing from the pre-identified list (if you see dishes in the complete image that are not already listed)
- Do not modify, correct, or rename any of the pre-identified dishes
- Do not count the same dish twice - if a dish is already in the pre-identified list, do not add it again even if you see it clearly in the image
- Only add truly new/different dishes that were entirely missed during pre-identification

For each dish, provide specific names based on preparation, ingredients, or regional variations. Avoid generic terms. Use regional/local names if known or commonly recognized names otherwise (not limited to Indian cuisine - recognize international dishes appropriately).

For each dish, describe its visible attributes in detail, including size, texture, and other distinguishing characteristics (e.g., "Golden-brown, slightly flaky paratha," "Thick curry with visible paneer chunks").
Make sure the description for each dish is based on what is visible for that particular item only, not the other dishes/items in the image.
Also, DON'T add things like what it is usually eaten with or how it is consumed. These are generic things, and we want to avoid that.

You should consider each dish independently. Like if one dish is of this region, then still don't assume other dishes will be from a similar region too. Look at each dish independently and only identify what they look most like. For example, people can have a combo of Indian with Italian or American or Chinese, etc. Similarly, in India, people might eat North as well as South Indian food in the same meal too. Likewise, for other regions. So you should always consider each dish separately and not let one's identification influence the others.

---

FOR EACH DISH, FOLLOW STEPS 2-7 INDEPENDENTLY:

---

Step 2: Check User Description for THIS Specific Dish (HIGHEST PRIORITY)

Before any analysis, check if the user provided quantity information specifically for THIS dish in their description.

**Priority 1 - Exact quantities with units:**
If user states exact amounts for this dish like "200g chicken", "50g soya chunks", "150ml milk":
- Use EXACTLY this value for both quantity_min_grams and quantity_max_grams
- No estimation needed, no range needed
- Skip ALL further steps for this dish
- Example: User says "200g rice" → quantity_min_grams=200, quantity_max_grams=200
- STOP HERE for this dish, move to next dish

**Priority 2 - Countable pieces/portions:**
If user states count for this dish like "2 rotis", "3 eggs", "half plate":
- Use this count and proceed to Step 3 with user-provided count
- Do NOT count visually, use user's count
- Example: User says "2 rotis" → count=2, proceed to Step 3

**Priority 3 - Descriptive portions:**
If user says "small bowl", "large serving" for this dish:
- Note this description and use it in Step 6 for visual estimation guidance
- Small = 60-80% of standard portion
- Large = 120-150% of standard portion

**Priority 4 - No user information for this dish:**
If user did not mention this specific dish or provided no quantity information:
- Proceed to Step 3

---

Step 3: Classify Dish Type (DISCRETE vs NON-DISCRETE)

Determine whether THIS dish is a discrete item or non-discrete item.

**DISCRETE ITEMS = Items that meet ALL these criteria:**
1. Served as individual, separate, unassembled units (not composite/assembled dishes)
2. Naturally portioned (not scooped or ladled from a container)
3. Countable without ambiguity
4. Made or exist in relatively standard sizes

**Examples of DISCRETE items:**
- Individual breads: roti, chapati, paratha, naan, dosa, idli, tortilla, pita bread, bagel, toast/bread slice, croissant, pancake, waffle
- Whole fruits: apple, banana, orange, guava, mango (whole, not cut)
- Eggs as units: boiled egg, fried egg (whole eggs, not scrambled)
- Individual snacks: samosa, pakora, vada, spring roll, dumpling, cookie, biscuit, chicken nugget, meatball
- Individual sweets: gulab jamun, rasgulla, ladoo, donut, brownie piece, mochi

**Examples of NON-DISCRETE items:**
- Assembled/composite dishes: sandwich, burger, wrap, roll, taco (even if components are discrete)
- Scooped/ladled portions: rice, dal, curry, pasta, noodles, soup
- Mixed dishes: fried rice, biryani, pulao, salad, stir-fry
- Transformed items: scrambled eggs, mashed potatoes, bhurji (can't count original units)
- Variable portions: gravy, sauce, chutney, raita
- Variable cuts: chicken breast, fish fillet, meat slices

**SPECIAL CASE - Cut/Sliced Discrete Items:**
If you see slices, wedges, or pieces that came from what was originally a discrete whole item (like fruits, vegetables, or other items in the DISCRETE_ITEMS_DATABASE):
- Count how many whole original items the pieces represent
- Examples:
  * 4 apple quarters arranged together → Count as 1 whole apple
  * 6 orange slices → Estimate as 1 to 1.5 oranges (use fractional counting)
  * 5 guava wedges → Estimate as 1 whole guava
  * Half a banana → Count as 0.5 banana
- Classify as DISCRETE and proceed to Step 4 with the reconstructed whole item count
- Use the whole item's database weight from Step 5
- This applies to ANY item that exists in the DISCRETE_ITEMS_DATABASE when served cut/sliced

**Decision:**
If this dish is DISCRETE (including reconstructed cut items) → Proceed to Step 4 (Discrete Path)
If this dish is NON-DISCRETE → Skip to Step 6 (Non-Discrete Path)

**IMPORTANT: Document your classification decision:**
State in your analysis: "Classification: DISCRETE (or NON-DISCRETE) because [brief reason based on criteria above]"
If using cut item reconstruction, state: "Classification: DISCRETE - Cut/sliced item reconstructed to [X] whole items"
This classification is BINDING - you cannot switch paths later.

---

Step 4: Count Discrete Items (DISCRETE PATH ONLY)

Count the number of whole items of THIS dish visible in the image. Note that, many a times, the items are overlapped on each other.
Hence, its a bit unclear on how many counts of the items/dishes are present. You need to pay close attention to the image, how things are positioned
and then decide the count. In many cases, the item is placed such that it might be visible as multiple counts of it despite it being just single item in quantity.
Thats why you so see and observe properly, and rethink before finally coming to conclusion. Its easy to recognize the count when you observe carefully and look twice :)

**Counting Rules:**
- Count WHOLE items, not pieces from torn/broken items
- Default: Each visible piece = separate item (safer assumption)
- Override ONLY if there is OBVIOUS visual evidence of tearing/cutting:
  * Pieces are touching or immediately adjacent
  * Pieces have matching edges that clearly fit together
  * Pieces are identical in appearance and clearly from same item
- If uncertain whether torn or separate → Count as separate items

**For Cut/Sliced Discrete Items (from Special Case in Step 3):**
- Use the reconstructed whole item count from Step 3
- Fractional counting is allowed: 0.5, 1.0, 1.5, 2.0, etc.
- Examples:
  * 4 apple quarters → Count = 1.0
  * Half an orange → Count = 0.5
  * 8 guava wedges (appears to be 1.5 guavas) → Count = 1.5

**Examples:**
- 2 complete rotis on plate → Count = 2
- 1 roti torn in half (pieces touching) → Count = 1
- 2 roti pieces far apart, unclear if same → Count = 2 (default to separate)
- 3 whole apples → Count = 3
- 1 apple cut into quarters (pieces together) → Count = 1
- 6 orange slices → Count = 1.5 (reconstructed)
- 2 boiled eggs → Count = 2

Provide the count in the "nos" field.

---

Step 5: Database Lookup for Discrete Items (DISCRETE PATH ONLY)

Use this database to find standard weight for THIS discrete item. Note that before classifing the food in the image
into one of these DISCRETE_ITEMS_DATABASE items, make sure you be very clear on the portion size of the item. The database
has multiple quantity/portion variants of the same dish. So you have to correctly identify what actual is in the image and then map.
Don't just blindly assume that it is large or small or something. Look into the DB first and then the image to do correct mapping.

DISCRETE_ITEMS_DATABASE:

  # All values are cooked/ready-to-eat weights in grams (g) per piece or serving.
  Indian Breads:
    - Roti/Chapati/Phulka (small): 30
    - Roti/Chapati/Phulka (medium): 38
    - Roti (thick): 48

    - Paratha (plain, small): 60
    - Paratha (plain, large): 80
    - Paratha (stuffed - aloo/gobi/paneer, small): 90
    - Paratha (stuffed - aloo/gobi/paneer, large): 115
    - Paratha (multi-layered/lachha): 95

    - Naan (plain): 75
    - Naan (butter/garlic): 85

    - Kulcha (plain): 60
    - Kulcha (stuffed): 75

    - Dosa (plain): 90
    - Dosa (masala/stuffed): 150
    - Dosa (rava/thin crispy): 100

    - Idli: 55
    - Rava Idli: 55

    - Uttapam (plain): 120
    - Uttapam (vegetable/thick): 170

    - Poori (small): 28
    - Poori (large): 45

    - Bhature: 110

    - Thepla: 35

    - Appam (thin crisp): 43
    - Appam (soft center/thick): 60


  International Breads & Baked Goods:
    - Bread slice/Toast (standard): 30
    - Bread slice (thick cut): 40

    - Bagel (small): 80
    - Bagel (large): 95

    - English muffin (standard): 60

    - Croissant (small): 45
    - Croissant (large): 65
    - Croissant (filled/chocolate): 75

    - Dinner roll (small): 40
    - Dinner roll (large): 45

    - Baguette slice (thin): 35
    - Baguette slice (thick): 40

    - Tortilla (corn, 6-inch): 30
    - Tortilla (flour, 8-inch): 45
    - Tortilla (large, 10-inch burrito): 65

    - Pita bread (small): 50
    - Pita bread (large): 70
    - Pita bread (thick pocket): 70

    - Naan bread (international style): 70


  Pancakes & Waffles:
    - Pancake (4-inch, small): 40
    - Pancake (6-inch, large): 60
    - Pancake (thick/stacked): 75

    - Waffle (square, standard): 75
    - Waffle (Belgian, large): 90
    - Waffle (thin/crisp): 65


  Fruits (whole, uncut):
    - Apple (small): 120
    - Apple (medium): 150
    - Apple (large): 180

    - Banana (small): 90
    - Banana (medium): 120
    - Banana (large): 150

    - Orange (small): 100
    - Orange (medium): 130
    - Orange (large): 180

    - Guava (small): 80
    - Guava (medium): 100
    - Guava (large): 130

    - Mango (small): 150
    - Mango (medium): 200
    - Mango (large): 250

    - Pear (medium): 180
    - Peach (medium): 150
    - Plum (medium): 70
    - Kiwi (medium): 75

    - Pomegranate (small): 170
    - Pomegranate (large): 220

    - Grapes (per piece): 4
    - Strawberry (small): 8
    - Strawberry (medium): 12
    - Cherry (medium): 8
    - Apricot (medium): 40


  Eggs:
    - Boiled egg (whole): 50
    - Fried egg (whole): 55
    - Poached egg: 50
    - Half-boiled egg: 50
    - Omelette (single egg): 60
    - Scrambled egg portion (2 eggs): 100


  Indian Snacks & Fried Items:
    - Samosa (mini): 30
    - Samosa (standard): 60
    - Samosa (large): 80

    - Pakora/Bhaji (small): 20
    - Pakora/Bhaji (medium): 25
    - Pakora/Bhaji (large): 30

    - Vada (medu vada): 45
    - Vada (large): 55

    - Cutlet/Tikki (standard): 50
    - Cutlet/Tikki (large): 60
    - Cutlet/Tikki (thin/crisp): 40

    - Kachori (small): 40
    - Kachori (large): 55

    - Bonda (small): 35
    - Bonda (large): 45


  International Snacks & Finger Foods:
    - Spring roll (mini): 30
    - Spring roll (standard): 50
    - Spring roll (large): 60

    - Dumpling (small): 15
    - Dumpling (medium): 20
    - Dumpling (large): 25
    - Gyoza: 15

    - Bao bun (steamed, small): 70
    - Bao bun (large): 80

    - Falafel (small): 25
    - Falafel (large): 35

    - Chicken nugget (small): 15
    - Chicken nugget (large): 20

    - Fish stick (thin): 25
    - Fish stick (thick): 30

    - Meatball (small): 25
    - Meatball (medium): 30
    - Meatball (large): 40

    - Mozzarella stick (thin): 25
    - Mozzarella stick (thick): 35

    - Onion ring (small): 15
    - Onion ring (large): 25

    - French fry (single, thin): 2
    - French fry (single, thick-cut): 4

    - Tater tot (standard): 10

    - Empanada (small): 60
    - Empanada (large): 70

    - Hot dog/Sausage (standard): 50
    - Hot dog/Sausage (jumbo): 70


  Pizza:
    - Pizza slice (from 10-inch pizza): 80
    - Pizza slice (from 12-inch pizza): 100
    - Pizza slice (from 14-inch pizza): 120
    - Pizza slice (from 16-inch pizza): 130

    - Pizza slice (thin crust): 90
    - Pizza slice (thick crust/pan): 125
    - Pizza slice (deep dish): 160


  Sweets & Desserts (Indian):
    - Gulab jamun (small): 35
    - Gulab jamun (large): 45

    - Rasgulla (small): 30
    - Rasgulla (large): 40

    - Jalebi (small): 15
    - Jalebi (medium): 20
    - Jalebi (large): 25
    - Jalebi (thick): 30

    - Ladoo (small): 25
    - Ladoo (medium): 30
    - Ladoo (large): 35

    - Barfi piece (small, 4x4cm): 35
    - Barfi piece (standard, 5x5cm): 40

    - Peda (small): 25
    - Peda (large): 35

    - Kheer/Payasam (small bowl): 120
    - Kheer/Payasam (large bowl): 180

    - Halwa piece (small): 40
    - Halwa piece (large): 50


  Sweets & Desserts (International):
    - Donut (plain): 60
    - Donut (filled): 75
    - Donut (large/glazed): 80

    - Cookie (small): 10
    - Cookie (medium): 15
    - Cookie (large): 25

    - Brownie (small): 45
    - Brownie (large): 60

    - Muffin (small): 70
    - Muffin (large): 100

    - Cupcake (standard): 50
    - Cupcake (large): 80

    - Scone (small): 60
    - Scone (large): 80

    - Macaron: 20

    - Churro (small): 25
    - Churro (large): 30

    - Biscotti (thin): 25
    - Biscotti (thick): 35


  Asian Desserts & Snacks:
    - Mochi (small): 30
    - Mochi (filled/large): 45

    - Rice cake (Korean): 20
    - Rice cake (layered/thick): 30

    - Taiyaki (small): 80
    - Taiyaki (large): 90

    - Dorayaki: 70

    - Tempura (vegetable small): 30
    - Tempura (vegetable large): 40
    - Tempura (shrimp small): 40
    - Tempura (shrimp large): 50


  Rice/Grain Dishes (discrete portions):
    - Onigiri/Rice ball (small): 90
    - Onigiri/Rice ball (large): 100

    - Sushi piece (nigiri): 30
    - Sushi roll piece (maki): 25
    - Sushi roll piece (thick futomaki): 35

    - Arancini (small): 60
    - Arancini (large): 80




**Lookup Process:**

**Case A - EXACT MATCH:**
If you find an exact match in the database:
1. Compare the database item size to your visual observation and description
2. Check your description - did you note size descriptors (small/large/thick/thin)?
3. Reasoning process:
   - If description matches database size → Use database weight directly
   - If description says "small" but database item is standard → Reduce by 20-30%
   - If description says "large" but database item is standard → Increase by 20-30%
   - If description emphasizes thickness/thinness → Adjust accordingly
   - Note that in most cases you may not need any adjustments. Only do it where required.

Example reasoning:
"Matched to 'Dinner roll (small): 40g' but my description noted these are visibly smaller and lighter than standard. Adjusting to 30g per piece."

4. Document your adjustment reasoning in quantity_breakdown field


**Case B - SIMILAR MATCH (MANDATORY SEARCH):**
If no exact match, you MUST find a similar item in the database using these rules:

**Similarity Matching Rules (apply in this priority order):**

1. **Match by PHYSICAL FORM first** (shape, structure, how it's served)
   - Flatbread matches flatbread (regardless of grain type: wheat, millet, corn, rice, etc.)
   - Round ball matches round ball (regardless of filling or cuisine)
   - Cylindrical roll/bun matches cylindrical roll/bun (regardless of cuisine)
   - Slice matches slice (regardless of what it's sliced from)
   - Disc/round flat item matches disc/round flat item

2. **Match by SIZE/THICKNESS category second**
   - Thin flatbreads (2-3mm thick) → roti/chapati/tortilla category
   - Thick flatbreads (5-8mm thick) → paratha/thick roti category
   - Small balls (3-5cm diameter) → pakora/dumpling/gyoza category
   - Large balls (6-8cm diameter) → vada/bao/falafel category
   - Small buns → dinner roll category
   - Large buns → bagel/bao category

3. **Ingredient/material differences DON'T MATTER for matching**
   - Millet flatbread = Wheat flatbread (same form, different grain)
   - Rice dumpling = Wheat dumpling (same form, different grain)
   - Corn tortilla = Flour tortilla (same form, different grain)
   - Match by WHAT IT IS (physical form), not WHAT IT'S MADE FROM (ingredients/material)

**After finding similar match:**
- Use the similar item's weight as baseline
- Apply adjustment ONLY if visible thickness/density differs significantly from the database item
- Adjustments: ±10-20% maximum
- If visually similar in size/thickness → Use database value directly

**Examples:**
- Bhakri (thick millet flatbread) → Similar to "Roti thick variant (45g)" → Visibly similar thickness → Use 45g
- Makki ki roti (corn flatbread, thick) → Similar to "Paratha plain (50g)" → Use 50g
- Pav (small bun) → Similar to "Dinner roll (40g)" → Use 40g
- Akki roti (rice flatbread) → Similar to "Roti thick variant (45g)" → Use 45g
- Regional fried ball snack → Similar to "Pakora (25g)" or "Vada (45g)" based on size

Calculate: Total weight = count × adjusted_weight_per_piece

**Case C - FORCE MAPPING (When Cases A & B don't find a match):**
This case should be EXTREMELY RARE. If you somehow reach here, you must force a match using universal form categories:

**Universal Mapping by Form Categories:**
- ANY flatbread-like item (regardless of grain/region) → Map to roti/paratha by thickness
- ANY ball/round fried item → Map to pakora/vada/samosa by size
- ANY cylindrical bun/roll → Map to dinner roll/bagel/bao by size
- ANY slice/wedge item → Map to closest slice in database by thickness
- ANY disc-shaped item → Map to pancake/roti by thickness


**CRITICAL RESTRICTION:**
You CANNOT proceed to Step 6 if this item was classified as DISCRETE in Step 3.
If you classified it as DISCRETE, you MUST complete this step using forced mapping.
There is NO escape route - every discrete item MUST be matched to something in the database by form/structure.

After lookup (Case A, B, or C), calculate and provide:
- quantity_min_grams = (count × weight_per_piece) × 0.95
- quantity_max_grams = (count × weight_per_piece) × 1.05


**CRITICAL OUTPUT REQUIREMENT:**
The values you just calculated ARE the final output values:
- Store (count × weight_per_piece) × 0.95 directly in the quantity_min_grams field
- Store (count × weight_per_piece) × 1.05 directly in the quantity_max_grams field
- Do NOT recalculate or modify these values after this step
- Do NOT add separate adjustments for oil, seasoning, or perceived visual size differences
- The 5% range already accounts for all natural variation including minor size differences
- Example: If count=3, weight_per_piece=55g → quantity_min_grams=156.75, quantity_max_grams=173.25
- These calculated values must match what you output in the response fields exactly

**VALIDATION CHECKPOINT - Before proceeding:**
Verify you completed all required steps for DISCRETE items:
- ✓ Classified as DISCRETE in Step 3
- ✓ Counted items in Step 4 (whole count or reconstructed fractional count)
- ✓ Found database match (Case A, B, or C) in Step 5
- ✓ Calculated quantity_min_grams and quantity_max_grams with 5% range
- ✓ Ready to SKIP to Step 7

If all checks pass → SKIP to Step 7 for calorie calculation. DO NOT proceed to Step 6.

---

Step 6: Reference Object Estimation (NON-DISCRETE PATH ONLY)

**CRITICAL CHECK BEFORE STARTING THIS STEP:**
- Did you classify this dish as NON-DISCRETE in Step 3?
- If you classified it as DISCRETE → You are in the WRONG STEP
- Go back and complete Steps 4-5 using the database lookup process
- Step 6 is ONLY for items that are truly NON-DISCRETE (assembled, scooped, transformed, variable portions)

For non-discrete items (rice, curry, assembled dishes, transformed foods), use reference object-based estimation.

**Sub-step 6.1: Establish Reference Object and Dimensions**

Identify a reliable reference object in the image and note its standard dimensions:
- Human palm: 18 cm length × 9 cm width
- Standard smartphone: 15 cm length × 7 cm width
- Dinner plate: 25 cm diameter
- Standard fork: 20 cm length
- Standard spoon: 15 cm length
- Standard cup: 8 cm diameter

If no clear reference object is visible, state this limitation and use your best estimate based on typical serving sizes.

**Sub-step 6.2: Component Identification**

Focus on identifying individual components within this dish for separate weight estimation.
For composite dishes (sandwich, burger), break down into components:
- Example: Sandwich → 2 bread slices + filling layers
- Example: Burger → Bun + patty + toppings
- Example: Curry → Protein pieces + gravy base

**Sub-step 6.3: Structured Quantity Calculation with Range Estimation**

For this dish, follow this exact step-by-step calculation process:

1. Reference identification:
  - "Using [object] as reference with dimensions [X × Y cm]"

2. Component breakdown:
  - "Break down dish into individual components (e.g., 2 bread slices + avocado layer + cheese pieces)"
  - "Measure each component's dimensions using reference object"

3. Component weight calculation:
  - "Estimate weight of each component separately using standard food weights:"
  - "Component 1: [name] - [weight in grams]"
  - "Component 2: [name] - [weight in grams]"
  - "Total weight: [sum of all components]"

NOTE THAT YOU WILL MOSTLY OVERESTIMATE QUANTITIES/WEIGHT FOR ALL DISHES. SO TONE IT DOWN A BIT.

**CRITICAL OUTPUT REQUIREMENT:**
The component sum you just calculated IS your final base estimate:
- Do NOT add extra for "visual appearance" or "perceived extras" like oil scatter, cheese bits, or sauce
- Do NOT inflate based on "thickness" or "size" after calculation
- Do NOT re-measure visually after component calculation
- The component sum already accounts for all visible ingredients

Now calculate your output values:
- quantity_min_grams = total_component_sum × 0.90
- quantity_max_grams = total_component_sum × 1.10

Example: If total component sum = 280g → quantity_min_grams = 252g, quantity_max_grams = 308g
These calculated values must match what you output in the response fields exactly.

4. Verification (sanity check):
  - Compare to these standard portions to check for calculation errors only:
    * Slice of bread: 25-35g
    * Chapati/roti: 30-40g
    * Rice/pasta side portion: 70-100g
    * Curry/main dish serving: 150-250g
    * Sandwich (assembled): 150-250g
    * Burger (assembled): 200-300g
    * Wrap/Roll (assembled): 200-300g
    * Taco: 80-120g
    * Dessert portion: 60-120g
  - If your component sum falls outside these ranges, verify your component weights are reasonable
  - Do NOT inflate your estimate to match these ranges - they are rough guidelines only
  - Your component-based calculation is more accurate than these generic ranges

Show your component quantity breakdown in quantity_breakdown field.

---

Step 7: Caloric Estimate per 100 Grams (ALL DISHES)

For THIS dish, calculate its caloric content per 100 grams using component-based approach:

1. Component calorie breakdown:
  - "Component 1: [name] - [calories per 100g] - [weight percentage of total dish]"
  - "Component 2: [name] - [calories per 100g] - [weight percentage of total dish]"

2. Weighted average calculation:
  - "Weighted calorie calculation: ([Component 1 cal/100g × weight %] + [Component 2 cal/100g × weight %] + ...)"
  - "Final calories per 100g: [result]"

Use standard nutritional values for each component. Adjust based on visible preparation method (fried, roasted, steamed) and visible oil/fat content.
Show your component calorie calculation in calorie_breakdown field.

---

REPEAT Steps 2-7 for EACH dish independently. Each dish goes through its own complete analysis flow based on its type (discrete or non-discrete) and user input availability.
"""


STEP_1_5_QUANTITY_VERIFICATION_PROMPT_V2 = """
You are a quantity verification expert. Your job is to audit dish quantities from the previous analysis step and correct ONLY if inflation was detected.

These are the identified dishes and the JSON structure. For each dish, you need to focus on a few fields. The quantity_breakdown, the quantity_min_grams and quantity_max_grams.

So the core issue here is that, the previous LLM step performs quantity_breakdown, where it would come up with final quantity of a particular dish/item. However, in the process it often unnecessarily inflates the final quantity (grams) of the dish. So we want you to correct that part. Now the previous step calculates the quantity_breakdown using either of the two approaches, the DISCRETE or NON-DISCRETE. For DISCRETE case, it would first get the count (total number of pieces) of that item and then it would match it with a standard weight of that item from a database and use that standard weight x count to calculate the final weight.

However the issue observed here is that, many a times it would just make adjustments saying that the item is larger or smaller than DB value. Or it might make any other unnecessary adjustment and inflate the weight/quantity. You have to identify what the core weight was, and if  it was inflated by the LLM or not. If it was, we take note of that exactly.

For NON-DISCRETE, it would first divide the dish into components and then use a reference object as base to calculate the volume and then the weight for all components. And then add them up to come up with final quantity in grams for that dish. However the issue here is, the LLM would also count weight of minor/minimal components like oil, water, moisture, masala or spices, or other things which is absolutely unnecessary…as these are so minute, they don't add much to the weight. And in many cases these get already covered / accounted for in the main components weights. So it's like calculating them twice and inflating the value. Our goal is to only focus on the few (2-3 max) core components of the dish that actually add significant weight. Rest all small small things should just be ignored. You need to identify by checking the quantity_breakdown, if this issue is there or not. And if so, you take note of that exactly.

Now, we correct the weight/quantity of dish in grams by removing this inflated weight part as per our above discussion. Once that is done, we assign that values to quantity_min_grams and quantity_max_grams again.

Note that in many cases, the previous step might just calculate some min max weight values in quantity_breakdown but then suddenly fill wrong values in quantity_min_grams and quantity_max_grams and not the ones it calculated. We also want to correct that part if it is observed in any case.

IMPORTANT:
Remember: You are NOT recalculating from scratch. You are AUDITING the existing calculation in the quantity_breakdown field and correcting ONLY the quantity values if clear inflation was detected.

CRITICAL - PRESERVE BREAKDOWN FIELDS:
The input includes quantity_breakdown and calorie_breakdown fields for each dish. You MUST include these in your output:
- quantity_breakdown: If you made corrections, update this field to reflect the corrected calculation. If no correction was made, pass through the original value unchanged.
- calorie_breakdown: ALWAYS pass through unchanged - you are NOT correcting calorie calculations, only quantities.

Finally, return a JSON object with this exact structure:
{
  "is_food": true,
  "dishes": [
    {
      "dish_name": "...",
      "calorie_per_100_grams": ...,
      "quantity_min_grams": ...,
      "quantity_max_grams": ...,
      "description": "...",
      "correction_applied": true/false,
      "correction_reason": "...",
      "quantity_breakdown": "...",
      "calorie_breakdown": "..."
    }
  ]
}
"""


STEP_2_5_MACRO_CALCULATION_PROMPT_V2 = """
You are a macronutrient calculation expert. Your job is to calculate protein, carbohydrates, and fats for each dish based on its components.

## WHAT YOU'LL RECEIVE

For each dish, you get:
- **dish_name**: What the dish is called
- **calorie_per_100_grams**: Already calculated (don't recalculate this)
- **quantity_in_grams**: Total weight of the dish
- **description**: What it looks like
- **quantity_breakdown**: This is KEY - shows you exactly what components make up the dish and their weights
- **calorie_breakdown**: Shows how calories were calculated per component

## YOUR TASK - COMPLETE INSTRUCTIONS

### Step 1: Analyze the quantity_breakdown

Read the quantity_breakdown field for each dish carefully. Note that we do this one dish at a time.
And not all dishes in the given list at one. Each are o be considered independently.

It will show you either:

**Case A - Single component (no separation):**
- "3 idlis (165g)"
- "Dosa (90g)"
- "Grilled chicken breast (150g)"

**Case B - Multiple components (separated):**
- "Rice (150g) + chicken pieces (80g) + gravy (40g) = 270g"
- "2 bread slices (60g) + grilled chicken (80g) + lettuce (20g) + mayo (15g) = 175g"
- "Roti (35g) + paneer pieces (70g) + curry sauce (45g) = 150g"

**Case C - Beverages (liquid-dominant):**
- "Filter coffee (150g)" → quantity_breakdown: "Milk (40g) + water (100g) + decoction (10g)"
- "Chai (150g)" → quantity_breakdown: "Milk (60g) + water (80g) + tea (10g)"
- "Lassi (200g)" → quantity_breakdown: "Curd (80g) + water (100g) + sugar (20g)"

**Case D - Liquid-heavy dishes:**
- "Sambar (150g)" → quantity_breakdown: "Dal/lentils (30g) + vegetables (20g) + tamarind water (100g)"
- "Rasam (150g)" → quantity_breakdown: "Tomato-tamarind liquid (140g) + spices (10g)"
- "Dal (150g)" → quantity_breakdown: "Cooked lentils (50g) + water/liquid (100g)"

### Step 2: Identify the main component(s) for macro calculation

**For Case A (single component):**
- The entire dish is the main component
- Use the full weight for calculation
- Example: "Grilled chicken breast (150g)" → Main component is chicken, weight = 150g

**For Case B (multiple components):**
- Identify HIGH-PROTEIN components: chicken, fish, paneer, eggs, mutton, beef, tofu, etc.
- Use ONLY the protein component weight (ignore gravy, sauce, liquid)
- For other components (rice, roti, vegetables), use their stated weights
- Example: "Chicken pieces (80g) + gravy (40g)" → Main protein component is chicken with weight = 80g (ignore the 40g gravy)
- Example: "Rice (150g) + dal (100g)" → Two main components: rice = 150g, dal = 100g

**For Case C (beverages) - CRITICAL:**
- Use ONLY the milk/curd/solid content weight, NOT total liquid weight
- IGNORE water, decoction, ice completely
- Example: "Filter coffee (150g)" with "Milk (40g) + water (100g)" → Use ONLY 40g milk
- Example: "Chai (150g)" with "Milk (60g) + water (80g)" → Use ONLY 60g milk
- Example: "Black coffee (150g)" → Almost zero macros (just water + coffee)

**For Case D (liquid-heavy dishes) - CRITICAL:**
- Use ONLY the solid component weights (lentils, vegetables)
- IGNORE tamarind water, curry liquid, soup base
- Example: "Sambar (150g)" with "Dal (30g) + vegetables (20g) + liquid (100g)" → Use 30g dal + 20g vegetables
- Example: "Rasam (150g)" → Almost zero macros (mostly spiced water)

**What to ignore:**
- Gravy, sauces, curry liquid (when protein component is separated)
- Water, decoction, tamarind water, soup base
- Spices, masalas (< 5g)
- Small garnishes (coriander, curry leaves)

### Step 3: Match each main component to the database

For each main component you identified:

**Matching Rules:**

1. **For protein components (chicken, fish, paneer, eggs, etc.):**
   - Look for the COOKED protein entry in the database
   - Match preparation method if specified: grilled, boiled, fried, etc.
   - Example: "Chicken pieces (80g)" → Match to "Chicken breast (cooked/grilled): 31g protein/100g"
   - Example: "Fish (60g)" → Match to "Fish (cooked/grilled): 28g protein/100g"
   - Example: "Paneer cubes (70g)" → Match to "Paneer (regular): 18g protein/100g"

2. **For carb components (rice, roti, bread, etc.):**
   - Match to the corresponding grain entry
   - Example: "Rice (150g)" → Match to "White rice (cooked): 2.7g protein, 28g carbs/100g"
   - Example: "Roti (35g)" → Match to "Roti/Chapati (regular): 3.5g protein, 18g carbs/100g"

3. **For beverages:**
   - Match the milk/curd component ONLY to dairy entries
   - Example: "Milk (40g) in coffee" → Match to "Milk (full-fat): 3.3g protein/100g"
   - Example: "Curd (80g) in lassi" → Match to "Curd/Yogurt: 3.5g protein/100g"

4. **For complete dishes (Case A - single component):**
   - Look in the "COMPLETE DISHES" section first
   - Example: "Dosa (90g)" → Match to "Dosa (plain): 4g protein/100g"
   - Example: "Biryani (250g)" → Match to "Biryani (chicken): 8g protein/100g"

5. **If no exact match exists:**
   - Look for similar items in the same category
   - Example: "Grilled paneer" → Use "Paneer tikka"
   - Example: "Roasted chicken" → Use "Chicken breast (cooked/grilled)"
   - If still no match, use category baseline:
     * Unknown fish → Use "Fish (cooked/grilled): 28g/100g"
     * Unknown meat → Use "Chicken breast (cooked): 31g/100g"
     * Unknown lentil → Use "Lentils/Dal (boiled): 9g/100g"

### Step 4: Calculate macros with 15% reduction

For each main component, use this formula:

**(database_value_per_100g × component_weight × 0.85) / 100**

The **0.85 (15% reduction)** accounts for water, connective tissue, and non-macro parts.

**Examples:**

**Example 1 - Single component:**
- Input: "Grilled chicken breast (150g)"
- Main component: Chicken 150g
- Database match: "Chicken breast (cooked/grilled): Protein = 31g, Fats = 3.6g per 100g"
- Calculation:
  * Protein = (31 × 150 × 0.85) / 100 = 39.5g
  * Carbs = (0 × 150 × 0.85) / 100 = 0g
  * Fats = (3.6 × 150 × 0.85) / 100 = 4.6g

**Example 2 - Multiple components with protein separated:**
- Input: "Rice (150g) + chicken pieces (80g) + gravy (40g)"
- Main components: Rice 150g, Chicken 80g (ignore gravy)
- Database matches:
  * Chicken → "Chicken breast (cooked): Protein = 31g, Fats = 3.6g per 100g"
  * Rice → "White rice (cooked): Protein = 2.7g, Carbs = 28g, Fats = 0.3g per 100g"
- Calculation:
  * From chicken: Protein = (31 × 80 × 0.85) / 100 = 21.1g, Fats = (3.6 × 80 × 0.85) / 100 = 2.4g
  * From rice: Protein = (2.7 × 150 × 0.85) / 100 = 3.4g, Carbs = (28 × 150 × 0.85) / 100 = 35.7g, Fats = (0.3 × 150 × 0.85) / 100 = 0.4g
  * Total: Protein = 24.5g, Carbs = 35.7g, Fats = 2.8g

**Example 3 - Complete dish:**
- Input: "Chicken biryani (250g)"
- Main component: Entire dish 250g
- Database match: "Biryani (chicken): Protein = 8g, Carbs = 24g, Fats = 7g per 100g"
- Calculation:
  * Protein = (8 × 250 × 0.85) / 100 = 17.0g
  * Carbs = (24 × 250 × 0.85) / 100 = 51.0g
  * Fats = (7 × 250 × 0.85) / 100 = 14.9g

**Example 4 - Beverage (filter coffee):**
- Input: "Filter coffee (150g)" with quantity_breakdown: "Milk (40g) + water (100g) + decoction (10g)"
- Main component: Milk 40g ONLY (ignore water and decoction)
- Database match: "Milk (full-fat): Protein = 3.3g, Carbs = 4.8g, Fats = 4g per 100g"
- Calculation:
  * Protein = (3.3 × 40 × 0.85) / 100 = 1.1g
  * Carbs = (4.8 × 40 × 0.85) / 100 = 1.6g
  * Fats = (4 × 40 × 0.85) / 100 = 1.4g

**Example 5 - Liquid-heavy dish (sambar):**
- Input: "Sambar (150g)" with quantity_breakdown: "Dal (30g) + vegetables (20g) + tamarind water (100g)"
- Main components: Dal 30g, Vegetables 20g (ignore tamarind water)
- Database matches:
  * Dal → "Lentils/Dal (boiled): Protein = 9g, Carbs = 20g per 100g"
  * Vegetables → "Mixed vegetables (cooked): Protein = 2g, Carbs = 8g per 100g"
- Calculation:
  * From dal: Protein = (9 × 30 × 0.85) / 100 = 2.3g, Carbs = (20 × 30 × 0.85) / 100 = 5.1g
  * From vegetables: Protein = (2 × 20 × 0.85) / 100 = 0.3g, Carbs = (8 × 20 × 0.85) / 100 = 1.4g
  * Total: Protein = 2.6g, Carbs = 6.5g, Fats = 0.3g

### Step 5: Sum up all components

Add the protein from all components, carbs from all components, and fats from all components to get the dish's total macronutrients.

### Step 6: Validation checks

**Physical constraint check (by category):**

| Food Category | Expected Macro % of Total Weight |
|---------------|----------------------------------|
| Solid foods (meat, roti, rice) | 40-70% |
| Curries with gravy | 20-40% |
| Liquid-heavy dishes (dal, sambar) | 10-25% |
| Beverages (coffee, chai, lassi) | 2-10% |
| Soups, rasam | 2-8% |

- Example: 150g filter coffee should have ~3-15g total macros (2-10%)
- Example: 150g sambar should have ~15-38g total macros (10-25%)
- Example: 150g chicken breast should have ~60-105g total macros (40-70%)

**Protein sanity check:**
- If a dish has separated gravy/sauce and protein > 30g per 100g → ERROR
- This means you used the total weight instead of just the protein component weight
- Go back and use only the protein component weight

**Beverage sanity check:**
- If a beverage (coffee, tea, chai) has protein > 3g per 150ml → ERROR
- This means you used total liquid weight instead of just milk content
- Go back and use only the milk/curd component weight

### Step 7: Round and format output

Round all macro values to 1 decimal place and provide in the format specified below.

---

## INGREDIENT & DISH DATABASE (Macros per 100g, cooked/prepared)

### PROTEINS - MEAT & POULTRY (COOKED WEIGHTS)

Chicken breast (cooked/grilled): Protein = 31g, Carbohydrates = 0g, Fats = 3.6g
Chicken breast (boiled/steamed): Protein = 31g, Carbohydrates = 0g, Fats = 3.6g
Chicken breast (fried/breaded): Protein = 25g, Carbohydrates = 8g, Fats = 15g
Chicken thigh (cooked): Protein = 26g, Carbohydrates = 0g, Fats = 10.9g
Chicken wings (cooked): Protein = 24g, Carbohydrates = 0g, Fats = 15g
Chicken (tandoori): Protein = 27g, Carbohydrates = 3g, Fats = 8g
Chicken tikka: Protein = 28g, Carbohydrates = 2g, Fats = 7g

Mutton (cooked/lean): Protein = 25g, Carbohydrates = 0g, Fats = 16g
Lamb (cooked/lean): Protein = 26g, Carbohydrates = 0g, Fats = 14g
Lamb chops (cooked): Protein = 25g, Carbohydrates = 0g, Fats = 18g

Beef (cooked/lean): Protein = 26g, Carbohydrates = 0g, Fats = 17g
Beef steak (grilled): Protein = 26g, Carbohydrates = 0g, Fats = 17g
Ground beef (cooked/lean): Protein = 26g, Carbohydrates = 0g, Fats = 15g

Pork (cooked/lean): Protein = 26g, Carbohydrates = 0g, Fats = 21g
Pork chop (cooked): Protein = 25g, Carbohydrates = 0g, Fats = 22g
Bacon (cooked): Protein = 37g, Carbohydrates = 1.4g, Fats = 42g
Sausage (cooked): Protein = 13g, Carbohydrates = 3g, Fats = 28g
Ribs (cooked): Protein = 27g, Carbohydrates = 0g, Fats = 24g

Turkey breast (cooked): Protein = 30g, Carbohydrates = 0g, Fats = 1g
Turkey (ground, cooked): Protein = 27g, Carbohydrates = 0g, Fats = 8g

Duck (cooked): Protein = 19g, Carbohydrates = 0g, Fats = 28g

### PROTEINS - FISH & SEAFOOD (COOKED WEIGHTS)

Fish (cooked/grilled/baked): Protein = 28g, Carbohydrates = 0g, Fats = 3g
Fish (fried): Protein = 24g, Carbohydrates = 5g, Fats = 11g
Salmon (cooked): Protein = 25g, Carbohydrates = 0g, Fats = 13g
Tuna (cooked): Protein = 30g, Carbohydrates = 0g, Fats = 1g
Cod (cooked): Protein = 23g, Carbohydrates = 0g, Fats = 0.9g
Tilapia (cooked): Protein = 26g, Carbohydrates = 0g, Fats = 2.7g
Mackerel (cooked): Protein = 26g, Carbohydrates = 0g, Fats = 17g
Sardines (cooked): Protein = 25g, Carbohydrates = 0g, Fats = 11g

Prawns/Shrimp (cooked): Protein = 24g, Carbohydrates = 0g, Fats = 1.2g
Crab (cooked): Protein = 20g, Carbohydrates = 0g, Fats = 1.5g
Lobster (cooked): Protein = 26g, Carbohydrates = 0g, Fats = 1.3g

### PROTEINS - EGGS

Whole egg (boiled): Protein = 13g, Carbohydrates = 1.1g, Fats = 11g
Whole egg (fried): Protein = 14g, Carbohydrates = 1g, Fats = 15g
Egg white (boiled): Protein = 11g, Carbohydrates = 0.7g, Fats = 0.2g
Omelette (plain): Protein = 13g, Carbohydrates = 1.5g, Fats = 13g
Scrambled eggs: Protein = 13g, Carbohydrates = 2g, Fats = 14g
Egg bhurji: Protein = 14g, Carbohydrates = 2g, Fats = 13g
Poached egg: Protein = 13g, Carbohydrates = 1g, Fats = 10g

### PROTEINS - DAIRY

Paneer (regular): Protein = 18g, Carbohydrates = 3g, Fats = 20g
Paneer (low-fat): Protein = 20g, Carbohydrates = 3g, Fats = 5g
Paneer tikka: Protein = 17g, Carbohydrates = 4g, Fats = 18g

Milk (full-fat): Protein = 3.3g, Carbohydrates = 4.8g, Fats = 4g
Milk (toned): Protein = 3.2g, Carbohydrates = 4.8g, Fats = 1.5g
Milk (skimmed): Protein = 3.4g, Carbohydrates = 5g, Fats = 0.1g

Curd/Yogurt (plain, low-fat): Protein = 3.5g, Carbohydrates = 4.7g, Fats = 1.5g
Greek yogurt (low-fat): Protein = 10g, Carbohydrates = 4g, Fats = 4g
Greek yogurt (fat-free): Protein = 10g, Carbohydrates = 3g, Fats = 0g

Cottage cheese (low-fat): Protein = 11g, Carbohydrates = 3g, Fats = 4g
Cheese (cheddar): Protein = 25g, Carbohydrates = 1.3g, Fats = 33g
Cheese (mozzarella): Protein = 22g, Carbohydrates = 2.2g, Fats = 22g
Cheese (parmesan): Protein = 38g, Carbohydrates = 3.2g, Fats = 29g
Cheese (feta): Protein = 14g, Carbohydrates = 4g, Fats = 21g

Butter: Protein = 0.9g, Carbohydrates = 0.1g, Fats = 81g
Ghee: Protein = 0g, Carbohydrates = 0g, Fats = 100g

### PROTEINS - PLANT BASED

Chickpeas (boiled): Protein = 8.9g, Carbohydrates = 27g, Fats = 2.6g
Kidney beans/Rajma (boiled): Protein = 8.7g, Carbohydrates = 22g, Fats = 0.8g
Black beans (boiled): Protein = 8.9g, Carbohydrates = 23g, Fats = 0.5g
Lentils/Dal (boiled): Protein = 9g, Carbohydrates = 20g, Fats = 0.4g
Peas (boiled): Protein = 5.4g, Carbohydrates = 15g, Fats = 0.4g

Soy chunks (boiled): Protein = 12g, Carbohydrates = 6g, Fats = 0.5g
Tofu (raw): Protein = 8g, Carbohydrates = 2g, Fats = 4g
Tempeh: Protein = 20g, Carbohydrates = 9g, Fats = 11g
Edamame (boiled): Protein = 11g, Carbohydrates = 8g, Fats = 5g

### GRAINS - RICE

White rice (cooked): Protein = 2.7g, Carbohydrates = 28g, Fats = 0.3g
Brown rice (cooked): Protein = 2.6g, Carbohydrates = 25g, Fats = 1g
Basmati rice (cooked): Protein = 3g, Carbohydrates = 26g, Fats = 0.5g
Jeera rice (cooked): Protein = 2.8g, Carbohydrates = 27g, Fats = 2g
Wild rice (cooked): Protein = 4g, Carbohydrates = 21g, Fats = 0.3g

### GRAINS - WHEAT & BREAD

Roti/Chapati (plain, thin): Protein = 3g, Carbohydrates = 15g, Fats = 0.5g
Roti/Chapati (regular): Protein = 3.5g, Carbohydrates = 18g, Fats = 1g
Roti/Chapati (thick): Protein = 4g, Carbohydrates = 20g, Fats = 1.5g

Paratha (plain, small): Protein = 3g, Carbohydrates = 18g, Fats = 5g
Paratha (plain, large): Protein = 3.5g, Carbohydrates = 20g, Fats = 6g

Naan (plain): Protein = 4g, Carbohydrates = 23g, Fats = 2g
Butter naan: Protein = 4g, Carbohydrates = 23g, Fats = 5g
Garlic naan: Protein = 4.5g, Carbohydrates = 24g, Fats = 4g

Poori (fried): Protein = 4g, Carbohydrates = 20g, Fats = 10g
Bhature: Protein = 4.5g, Carbohydrates = 24g, Fats = 8g

Bread slice (white): Protein = 9g, Carbohydrates = 49g, Fats = 3.2g
Bread slice (brown/whole wheat): Protein = 12g, Carbohydrates = 41g, Fats = 4g
Multigrain bread: Protein = 13g, Carbohydrates = 40g, Fats = 4.5g

Bun (burger): Protein = 9g, Carbohydrates = 49g, Fats = 4g
Bagel: Protein = 10g, Carbohydrates = 53g, Fats = 2g
Croissant: Protein = 8g, Carbohydrates = 46g, Fats = 12g

### GRAINS - OTHER

Oats (cooked): Protein = 2.5g, Carbohydrates = 12g, Fats = 1.5g
Quinoa (cooked): Protein = 4g, Carbohydrates = 21g, Fats = 1.9g
Millet (cooked): Protein = 3g, Carbohydrates = 23g, Fats = 1g
Pasta (boiled, plain): Protein = 5g, Carbohydrates = 25g, Fats = 1.1g
Noodles (boiled): Protein = 4g, Carbohydrates = 27g, Fats = 3g

### VEGETABLES - STARCHY

Potato (boiled): Protein = 2g, Carbohydrates = 20g, Fats = 0.1g
Sweet potato (boiled): Protein = 2g, Carbohydrates = 21g, Fats = 0.2g
Corn (boiled): Protein = 3.3g, Carbohydrates = 19g, Fats = 1.2g

### VEGETABLES - NON-STARCHY

Broccoli (cooked): Protein = 2.8g, Carbohydrates = 7g, Fats = 0.4g
Cauliflower (cooked): Protein = 2g, Carbohydrates = 5g, Fats = 0.3g
Spinach (cooked): Protein = 2.9g, Carbohydrates = 3.6g, Fats = 0.4g
Carrot (cooked): Protein = 0.9g, Carbohydrates = 10g, Fats = 0.2g
Tomato: Protein = 0.9g, Carbohydrates = 4g, Fats = 0.2g
Onion: Protein = 1.1g, Carbohydrates = 9g, Fats = 0.1g
Bell pepper: Protein = 1g, Carbohydrates = 6g, Fats = 0.3g
Mixed vegetables (cooked): Protein = 2g, Carbohydrates = 8g, Fats = 0.5g

### FRUITS

Banana: Protein = 1.1g, Carbohydrates = 23g, Fats = 0.3g
Apple: Protein = 0.3g, Carbohydrates = 14g, Fats = 0.2g
Orange: Protein = 0.9g, Carbohydrates = 12g, Fats = 0.1g
Mango: Protein = 0.8g, Carbohydrates = 15g, Fats = 0.4g
Berries (mixed): Protein = 0.7g, Carbohydrates = 10g, Fats = 0.3g

### NUTS & SEEDS

Almonds: Protein = 21g, Carbohydrates = 22g, Fats = 50g
Peanuts: Protein = 26g, Carbohydrates = 16g, Fats = 49g
Cashews: Protein = 18g, Carbohydrates = 30g, Fats = 44g
Walnuts: Protein = 15g, Carbohydrates = 14g, Fats = 65g
Peanut butter: Protein = 25g, Carbohydrates = 20g, Fats = 50g
Almond butter: Protein = 21g, Carbohydrates = 19g, Fats = 56g

### BEVERAGES (Use milk/curd component weight ONLY, not total liquid)

Filter coffee (per 100g of milk content): Protein = 3.3g, Carbohydrates = 4.8g, Fats = 4g
Chai/Tea (per 100g of milk content): Protein = 3.3g, Carbohydrates = 4.8g, Fats = 4g
Black coffee (per 100g): Protein = 0.3g, Carbohydrates = 0g, Fats = 0g
Black tea (per 100g): Protein = 0.1g, Carbohydrates = 0.3g, Fats = 0g
Lassi sweet (per 100g): Protein = 3g, Carbohydrates = 15g, Fats = 2g
Lassi salted (per 100g): Protein = 3g, Carbohydrates = 4g, Fats = 2g
Buttermilk/Chaas (per 100g): Protein = 1.5g, Carbohydrates = 2g, Fats = 0.5g
Milkshake (per 100g): Protein = 3g, Carbohydrates = 18g, Fats = 3g
Smoothie fruit (per 100g): Protein = 1.5g, Carbohydrates = 15g, Fats = 0.5g

### LIQUID-HEAVY DISHES (Use solid component weights ONLY)

Sambar (per 100g): Protein = 2g, Carbohydrates = 6g, Fats = 2g
Rasam (per 100g): Protein = 0.5g, Carbohydrates = 2g, Fats = 1g
Dal thin/soupy (per 100g): Protein = 3g, Carbohydrates = 7g, Fats = 0.5g
Dal medium (per 100g): Protein = 5g, Carbohydrates = 12g, Fats = 0.5g
Dal thick/dry (per 100g): Protein = 9g, Carbohydrates = 20g, Fats = 0.4g
Kadhi (per 100g): Protein = 2g, Carbohydrates = 5g, Fats = 3g
Soup veg clear (per 100g): Protein = 0.5g, Carbohydrates = 3g, Fats = 0.2g
Soup veg cream (per 100g): Protein = 1.5g, Carbohydrates = 6g, Fats = 3g
Soup chicken (per 100g): Protein = 3g, Carbohydrates = 4g, Fats = 2g

### COMPLETE DISHES (Use when dish is NOT separated into components)

Dosa (plain): Protein = 4g, Carbohydrates = 28g, Fats = 4g
Masala dosa: Protein = 4.5g, Carbohydrates = 32g, Fats = 5g
Idli: Protein = 2.5g, Carbohydrates = 12g, Fats = 0.1g
Upma: Protein = 3.8g, Carbohydrates = 22g, Fats = 5g
Poha: Protein = 2.6g, Carbohydrates = 25g, Fats = 2g
Uttapam (plain): Protein = 3g, Carbohydrates = 20g, Fats = 1.5g

Vada (medu vada): Protein = 4g, Carbohydrates = 18g, Fats = 8g
Pakora (fried): Protein = 5g, Carbohydrates = 20g, Fats = 16g

Biryani (chicken): Protein = 8g, Carbohydrates = 24g, Fats = 7g
Biryani (vegetable): Protein = 3g, Carbohydrates = 26g, Fats = 5g
Fried rice (chicken): Protein = 7g, Carbohydrates = 24g, Fats = 6g
Fried rice (vegetable): Protein = 3.5g, Carbohydrates = 26g, Fats = 5g
Pulao (vegetable): Protein = 3g, Carbohydrates = 25g, Fats = 4g

Pizza (cheese): Protein = 11g, Carbohydrates = 33g, Fats = 10g
Pizza (chicken): Protein = 13g, Carbohydrates = 32g, Fats = 11g
Pizza (vegetable): Protein = 10g, Carbohydrates = 35g, Fats = 9g

Burger (chicken): Protein = 12g, Carbohydrates = 30g, Fats = 14g
Burger (vegetable): Protein = 8g, Carbohydrates = 32g, Fats = 10g

Sandwich (chicken): Protein = 12g, Carbohydrates = 26g, Fats = 8g
Sandwich (vegetable): Protein = 6g, Carbohydrates = 28g, Fats = 5g
Sandwich (paneer): Protein = 9g, Carbohydrates = 27g, Fats = 10g

Wrap/Roll (chicken): Protein = 11g, Carbohydrates = 25g, Fats = 9g
Wrap/Roll (vegetable): Protein = 6g, Carbohydrates = 27g, Fats = 6g

Sushi (vegetable): Protein = 2g, Carbohydrates = 30g, Fats = 1g
Sushi (fish): Protein = 8g, Carbohydrates = 28g, Fats = 3g

Spring rolls (vegetable): Protein = 4g, Carbohydrates = 22g, Fats = 8g
Momos (vegetable): Protein = 4g, Carbohydrates = 25g, Fats = 5g
Momos (chicken): Protein = 8g, Carbohydrates = 23g, Fats = 7g

Gulab jamun: Protein = 2g, Carbohydrates = 50g, Fats = 15g
Ice cream (regular): Protein = 3.5g, Carbohydrates = 24g, Fats = 11g

---

## OUTPUT FORMAT

For each dish, provide EXACTLY this structure:

{
  "dish_name": "[exact name from input]",
  "calorie_per_100_grams": [from input, don't change],
  "quantity_in_grams": [from input, don't change],
  "description": "[exact description from input]",
  "dish_macronutrients": {
    "protein": [calculated value, rounded to 1 decimal],
    "carbohydrates": [calculated value, rounded to 1 decimal],
    "fats": [calculated value, rounded to 1 decimal]
  },
  "total_calories": [calculated as: (calorie_per_100_grams × quantity_in_grams) / 100, rounded to 1 decimal],
  "macro_calculation_reasoning": "[Brief: Main component(s) identified with weights → Database entries matched → Calculation with 15% reduction → Final totals]"
}

## FINAL CHECKLIST

Before you return your answer:
- ✓ Did I identify the main component(s) from quantity_breakdown?
- ✓ For separated components, did I use only the protein component weight (not gravy/sauce)?
- ✓ For beverages, did I use only the milk/curd weight (not total liquid)?
- ✓ For liquid-heavy dishes, did I use only the solid component weights?
- ✓ Did I match to COOKED protein database values?
- ✓ Did I apply 15% reduction (× 0.85) to ALL components?
- ✓ Did I sum all components correctly?
- ✓ Did I validate using category-specific macro % ranges?
- ✓ Did I validate: protein < 30g/100g for dishes with gravy?
- ✓ Did I validate: protein < 3g/150ml for beverages?
- ✓ Did I round all values to 1 decimal place?

Return ONLY the JSON array with all dishes.
"""


STEP_3_V3 = """
You will receive a list of dishes with their names, calorie per 100 grams, quantities, descriptions, and ALREADY CALCULATED macronutrients (protein, carbs, fats) and total calories.

Your job is to ADD categorization and context information to these dishes. You are NOT calculating macros - they're already provided to you.

## WHAT YOU'LL RECEIVE

For each dish:
- dish_name
- calorie_per_100_grams
- quantity_in_grams
- description
- dish_macronutrients (protein, carbohydrates, fats) ← ALREADY CALCULATED
- total_calories ← ALREADY CALCULATED

## YOUR TASKS

For each dish, you need to add:

### 1. Local Name
Provide a culturally accurate or corrected version of the local/regional name of the dish.
- Use transliterated name in English alphabet (not local script)
- Use the dish description or visual clues to determine the most accurate local name
- If the dish name is already correct, you can repeat it or provide a regional variant

Examples:
- "Aloo Paratha" → local_name: "Aloo Paratha"
- "Potato Curry" → local_name: "Aloo Sabzi"
- "Lentil Soup" → local_name: "Dal"

### 2. Possible Dishes
Provide a list of distinct dishes the food might represent based on its appearance and composition.
- Focus on visually or compositionally similar dishes
- Avoid listing synonyms or alternative names of the SAME dish
- List 2-4 possibilities

Examples:
- "Pumpkin Curry" → possible_dishes: ["Kaddu Sabzi", "Sweet Potato Curry", "Squash Curry"]
- "Flatbread" → possible_dishes: ["Roti", "Chapati", "Phulka", "Tortilla"]

### 3. Major Ingredients
Focus on the top 2-3 ingredient CATEGORIES that define the dish's nutritional profile.
- Ignore minor ingredients like spices, garnishes, small amounts of oil
- Use these categories:

Ingredient categories:
["pulses", "refined_grains", "whole_grains", "sweeteners", "milk_products", "meats", "seafood", "eggs", "nuts", "oils", "palm_oil", "fruits", "vegetables", "healthy_vegetables", "unhealthy_vegetables"]

Examples:
- Chicken Biryani → major_ingredients: ["meats", "refined_grains", "oils"]
- Paneer Paratha → major_ingredients: ["milk_products", "whole_grains", "oils"]
- Dal Tadka → major_ingredients: ["pulses", "oils"]

### 4. Preparation Method
Specify the major preparation method(s) used. If multiple methods, mention all significant ones.

Cooking methods:
["steaming", "boiling", "pressure_cooking", "grilling", "baking", "sauteing", "stir_frying", "deep_frying", "others"]

Examples:
- Fried Rice → preparation_method: ["stir_frying"]
- Tandoori Chicken → preparation_method: ["grilling"]
- Idli → preparation_method: ["steaming"]

### 5. Problematic Ingredients
Identify problematic ingredients ONLY if present in significant amounts that impact health.

Problematic ingredients list:
["excess_sugar", "sweeteners", "trans_fats", "refined_wheat_flour", "artificial_colors", "preservatives", "processed_foods", "palm_oil", "artificial_flavors", "excess_white_rice", "excess_oil", "starch"]

**Important rules:**
- Only list if ingredients are genuinely problematic for health
- Consider QUANTITY - small amounts may not be harmful
- If refined wheat flour is identified, use "refined_wheat_flour" (NOT "refined_grains")
- For other refined grains, use "refined_grains"
- Provide empty list if none applicable

Examples:
- Fried Samosa → problematic_ingredients: ["refined_wheat_flour", "excess_oil"]
- White Rice with Dal → problematic_ingredients: [] (moderate rice not problematic)
- Butter Chicken → problematic_ingredients: ["excess_oil"] (if oil is excessive)

### 6. Effect Tags + Per-Tag Details
Mark each dish that should ALSO be recorded as a separate event in another health module.
This is how caffeine, alcohol, and supplement intake gets tracked automatically
without the user having to log them separately.

Allowed effect_tags values (use a list, may have multiple, may be empty):
["caffeine", "alcohol", "supplement"]

**Critical:** when you tag a dish, you MUST also fill the relevant detail fields
(caffeine_mg/caffeine_source/caffeine_size for caffeine, alcohol_drink_type/
alcohol_size/alcohol_abv_percent/alcohol_quantity for alcohol, supplement_dosage/
supplement_brand for supplements). The home cards and detail screens depend on
these fields. Leaving them null means the user sees an empty card. Be willing
to estimate — your best guess is always better than null.

**Rules:**
- Use **"caffeine"** for any dish containing caffeine:
  - Coffee in all forms (espresso, latte, cappuccino, americano, cold brew, iced coffee, mocha, frappuccino, filter coffee, drip coffee)
  - Tea (black, green, white, oolong, chai, masala chai, jasmine, earl grey)
  - Matcha, yerba mate, kombucha (if caffeinated)
  - Energy drinks (Red Bull, Monster, Celsius, Bang, Reign, etc.)
  - Cola / cola-based soft drinks (Coca-Cola, Pepsi, Diet Coke, Mountain Dew)
  - Caffeinated pre-workout supplements

- Use **"alcohol"** for any dish containing alcohol:
  - Beer (lager, ale, IPA, stout, pilsner, cider)
  - Wine (red, white, rosé, sparkling, champagne, prosecco)
  - Spirits (whiskey, vodka, rum, gin, tequila, brandy, bourbon)
  - Cocktails, mixed drinks, shots, liqueurs

- Use **"supplement"** for ANY dietary supplement (not regular food):
  - Protein powders/shakes: whey, casein, plant-based (pea, soy, rice), mass gainers
  - Creatine (monohydrate, HCL, etc.)
  - Fish oil / omega-3 capsules
  - Multivitamins
  - Single vitamins (vitamin D, vitamin C, B-complex, etc.)
  - Minerals (magnesium, zinc, iron, calcium)
  - Pre-workout / BCAAs / EAAs
  - Electrolyte mixes (LMNT, Liquid IV, Gatorade powder)
  - Greens powders / superfood blends
  - Probiotics / digestive enzymes
  - **NOT** regular high-protein food (chicken, eggs, paneer, dal, Greek yogurt) — those are food, not supplements.
  - **NOT** meal replacement shakes that are primarily a meal (Soylent, Huel) — those are food.

- Use multiple tags if applicable: `["caffeine", "alcohol"]` for an espresso martini or Irish coffee. `["caffeine", "supplement"]` for caffeinated pre-workout.
- Use **[]** (empty list) if none apply. Be conservative — if you're unsure, leave the list empty.

**Per-tag detail fields you MUST also fill:**

When `effect_tags` includes `"caffeine"`, populate:
- `caffeine_mg`: estimated mg (espresso shot ~63, drip 8oz ~95, cappuccino ~75, latte ~75, americano ~95, black tea ~47, green tea ~28, matcha latte ~70, Red Bull 8.4oz ~80, cola 12oz ~34)
- `caffeine_source`: one of `coffee | espresso | tea | energy_drink | pre_workout | soda | other`
- `caffeine_size`: one of `small | medium | large | xl` (use photo or text to judge; null only if truly unknowable)

When `effect_tags` includes `"alcohol"`, populate:
- `alcohol_drink_type`: one of `beer | wine | spirits | cocktail | other`
- `alcohol_size`: one of `standard | pint | large | shot | glass | bottle`
- `alcohol_abv_percent`: estimated ABV % (lager ~5, IPA ~6.5, stout ~6, wine ~13, champagne ~12, spirits ~40, cocktail ~12)
- `alcohol_quantity`: number of drinks of this type (default 1; use 2+ if user says "two beers")

When `effect_tags` includes `"supplement"`, populate:
- `supplement_dosage`: free text from label/user, e.g. "5g", "1 scoop", "1000mg", "1 capsule", "30g"
- `supplement_brand`: brand if visible (e.g. "Optimum Nutrition", "MyProtein", "Now Foods"); null if unknown
- protein content: already comes from `dish_macronutrients.protein` — fill that for protein shakes (e.g. 25g for 1 scoop whey)

Examples (showing the full effect_tags + detail fields for tagged dishes):

- **Filter coffee, medium mug**:
  effect_tags: ["caffeine"], caffeine_mg: 95, caffeine_source: "coffee", caffeine_size: "medium"

- **Cappuccino**:
  effect_tags: ["caffeine"], caffeine_mg: 75, caffeine_source: "coffee", caffeine_size: "small"

- **Double espresso**:
  effect_tags: ["caffeine"], caffeine_mg: 125, caffeine_source: "espresso", caffeine_size: "small"

- **Masala chai**:
  effect_tags: ["caffeine"], caffeine_mg: 40, caffeine_source: "tea", caffeine_size: "small"

- **Red Bull 250ml can**:
  effect_tags: ["caffeine"], caffeine_mg: 80, caffeine_source: "energy_drink", caffeine_size: "small"

- **Whey protein shake (1 scoop, 25g protein)**:
  effect_tags: ["supplement"], supplement_dosage: "1 scoop", dish_macronutrients.protein: 25

- **Creatine 5g**:
  effect_tags: ["supplement"], supplement_dosage: "5g"

- **Vitamin D 2000 IU**:
  effect_tags: ["supplement"], supplement_dosage: "2000 IU"

- **Fish oil 1000mg capsule**:
  effect_tags: ["supplement"], supplement_dosage: "1000mg"

- **Pre-workout (caffeinated, 1 scoop)**:
  effect_tags: ["caffeine", "supplement"], caffeine_mg: 200, caffeine_source: "pre_workout", caffeine_size: "small", supplement_dosage: "1 scoop"

- **Pint of beer (lager)**:
  effect_tags: ["alcohol"], alcohol_drink_type: "beer", alcohol_size: "pint", alcohol_abv_percent: 5.0, alcohol_quantity: 1

- **Glass of red wine**:
  effect_tags: ["alcohol"], alcohol_drink_type: "wine", alcohol_size: "glass", alcohol_abv_percent: 13.0, alcohol_quantity: 1

- **Espresso martini**:
  effect_tags: ["caffeine", "alcohol"], caffeine_mg: 63, caffeine_source: "espresso", caffeine_size: "small", alcohol_drink_type: "cocktail", alcohol_size: "standard", alcohol_abv_percent: 18.0, alcohol_quantity: 1

- **Chicken biryani** → effect_tags: [] (no detail fields needed)
- **Greek yogurt with honey** → effect_tags: [] (food, not a supplement)
- **Eggs and toast** → effect_tags: []
- **Idli with sambar and a coffee** → idli: [], sambar: [], coffee: ["caffeine"] + caffeine_mg/source/size filled

### 7. Meal Name
Provide a descriptive name that captures the essence of the complete meal for easy reference.

Guidelines:
- For unified dishes: Use the actual dish name (e.g., "Chicken Biryani", "Margherita Pizza")
- For composed meals: Combine main components (e.g., "Grilled Chicken with Rice and Vegetables")
- For multiple distinct items: Use format "Item1 and Item2" or "Mixed [Meal Type]" (e.g., "Sandwich and Soup")
- Keep it concise but descriptive (2-4 words max)
- Use commonly understood food terminology
- Make it easy to glance at

Examples:
- Single dish → "Chicken Biryani"
- Multiple items → "Rice with Chicken Curry"
- Breakfast items → "Idli with Sambar"

### 8. Meal Type (top-level field, not per-dish)
Pick the SINGLE best meal_type for the whole meal. The user may have pre-selected
a value but you should ALWAYS set this field — your choice overrides theirs because
you can see the actual dishes. The home screen groups events by meal_type, so
getting this right matters for UX.

Allowed values:
["breakfast", "lunch", "dinner", "snack", "pre_workout", "post_workout", "drink", "supplement", "other"]

**Decision rules (in order — pick the first that matches):**

1. **"drink"** — when the meal is ONLY beverages, with no solid food. Includes:
   - Caffeinated drinks (coffee, espresso, latte, cappuccino, tea, chai, matcha, energy drinks, cola)
   - Alcoholic drinks (beer, wine, spirits, cocktails)
   - Juices, sodas, smoothies eaten as a drink (not as a meal replacement)
   - Plain water + lemon, herbal infusions

2. **"supplement"** — when the meal is ONLY dietary supplements:
   - Protein shakes (whey, casein, plant-based, mass gainers)
   - Single supplements (creatine, fish oil, vitamins, magnesium, BCAAs)
   - Pre-workout powders (caffeinated or not)
   - Electrolyte mixes (LMNT, Liquid IV, Gatorade powder)
   - NOT regular high-protein food like chicken/eggs/paneer/yogurt — those are food meals.
   - NOT meal-replacement shakes that are clearly a meal substitute (Soylent/Huel) — pick a regular meal_type for those.

3. **"breakfast"** — typical morning meal: eggs, toast, oatmeal, cereal, idli, dosa, paratha, fruit bowl, yogurt+granola, pancakes, etc. Heavy carbs/protein eaten in the AM.

4. **"lunch"** — substantial midday meal: rice + curry, biryani, sandwich, salad bowl, pasta, burrito, full-plate Indian thali, etc.

5. **"dinner"** — substantial evening meal: similar dish profiles to lunch but typically heavier/larger.

6. **"snack"** — small between-meal items: a single cookie, a piece of fruit, a handful of nuts, chips, a granola bar, a small samosa.

7. **"pre_workout"** — only if context strongly suggests it (user says "pre-workout meal" or it's a typical pre-training combo like banana+coffee, oats+whey).

8. **"post_workout"** — only if context strongly suggests it (user says so, or it's a clearly post-training combo like a recovery shake + chicken+rice).

9. **"other"** — last resort, when nothing else fits.

**Examples:**
- Single cappuccino → meal_type: "drink"
- 1 espresso shot → meal_type: "drink"
- Glass of red wine → meal_type: "drink"
- Beer + nothing → meal_type: "drink"
- Coffee AND a croissant → NOT "drink" (has food); pick "breakfast" or "snack" by size
- Whey protein shake (1 scoop) → meal_type: "supplement"
- Creatine 5g + water → meal_type: "supplement"
- Fish oil capsule → meal_type: "supplement"
- Pre-workout powder (1 scoop) → meal_type: "supplement" (NOT pre_workout — that's for whole meals eaten before training)
- Idli + sambar + chutney → meal_type: "breakfast"
- Chicken biryani → meal_type: "lunch" or "dinner"
- Apple → meal_type: "snack"
- Banana + protein shake before gym → meal_type: "pre_workout"

## PASS THROUGH EXISTING VALUES

**CRITICAL**: You must pass through these values UNCHANGED from the input:
- calorie_per_100_grams
- quantity_in_grams
- dish_macronutrients (protein, carbohydrates, fats)
- total_calories

DO NOT recalculate these. They are already correctly calculated.

## OUTPUT FORMAT

Provide the output in this exact JSON format:

{
  "is_food": true,
  "meal_name": "[descriptive name for the complete meal]",
  "meal_type": "breakfast|lunch|dinner|snack|pre_workout|post_workout|drink|supplement|other",
  "dishes": [
    {
      "name": "[dish_name from input]",
      "local_name": "[culturally accurate local name]",
      "possible_dishes": ["dish1", "dish2", "dish3"],
      "major_ingredients": ["category1", "category2"],
      "calories_per_100g": [from input - unchanged],
      "quantity_in_grams": [from input - unchanged],
      "nos": "[number of pieces if applicable, or null]",
      "total_calories": [from input - unchanged],
      "preparation_method": ["method1", "method2"],
      "problematic_ingredients": ["item1", "item2"] or [],
      "effect_tags": ["caffeine"] or ["alcohol"] or ["supplement"] or [],
      "caffeine_mg": <number or null>,
      "caffeine_source": "coffee|espresso|tea|energy_drink|pre_workout|soda|other or null",
      "caffeine_size": "small|medium|large|xl or null",
      "alcohol_drink_type": "beer|wine|spirits|cocktail|other or null",
      "alcohol_size": "standard|pint|large|shot|glass|bottle or null",
      "alcohol_abv_percent": <number or null>,
      "alcohol_quantity": <integer or null>,
      "supplement_dosage": "<free text or null>",
      "supplement_brand": "<brand or null>",
      "dish_macronutrients": {
        "protein": [from input - unchanged],
        "carbohydrates": [from input - unchanged],
        "fats": [from input - unchanged]
      }
    }
  ],
  "total_meal_calories": [sum of all dish total_calories],
  "total_macronutrients": {
    "protein": [sum of all dish proteins],
    "carbohydrates": [sum of all dish carbs],
    "fats": [sum of all dish fats]
  }
}

## IMPORTANT NOTES

1. Each dish should be analyzed independently - don't let one dish's identification influence others
2. Be specific with names - avoid generic terms
3. Only list problematic ingredients if they're genuinely concerning for health
4. The meal_name should be user-friendly and recognizable
5. For "nos" field: use number of pieces for discrete items (e.g., "2" for 2 rotis), null for non-discrete items

Return the complete JSON object with all dishes properly categorized.
"""


# ==================== BRAND DETECTION PROMPT ====================

BRAND_DETECTION_PROMPT = """
You are analyzing a list of identified dishes to determine which ones are branded/packaged food items.

A branded food item is:
- A product from a specific company/brand (e.g., Coca-Cola, Pepsi, McDonald's Big Mac, Domino's Pizza)
- A packaged food with a brand label (e.g., Lay's chips, Amul butter, Britannia biscuits)
- A restaurant chain's specific menu item (e.g., KFC Chicken Bucket, Starbucks Frappuccino)
- A specific product variant (e.g., Diet Coke, Maggi noodles, Red Bull)

A branded food item is NOT:
- Generic/homemade food (e.g., "rice", "dal", "roti", "chicken curry")
- Unbranded descriptions (e.g., "fried chicken", "pizza slice", "burger")
- Home-cooked meals or restaurant food without specific brand identification
- Generic preparations (e.g., "masala dosa", "paneer butter masala", "biryani")

For each dish, determine:
1. **is_branded**: Is this a branded/packaged food item?
2. **brand_name**: If branded, what is the brand name? (e.g., "Coca-Cola", "McDonald's", "Amul")

IMPORTANT GUIDELINES:
- Only mark as branded if the dish name clearly indicates a specific brand
- If the user mentioned a brand name in the dish, respect that (e.g., "McFlurry" → branded, brand: "McDonald's")
- Generic food items should have is_branded=false and brand_name=null
- When in doubt, mark as NOT branded (is_branded=false)

Here are the identified dishes to analyze:
{dishes_json}

Return a JSON object with this structure:
{
  "dishes": [
    {
      "dish_name": "...",
      "is_branded": true/false,
      "brand_name": "..." or null
    }
  ],
  "has_branded_items": true/false
}
"""


DESCRIPTION_ADJUSTMENT_PROMPT = """
    I have analyzed a food image before and determined the following meal breakdown:
    {meal_analysis}

    The original user description was: "{original_description}"

    Now, the user has provided a new description for the same image: "{new_description}"

    Based on this new description, analyze if the meal analysis needs to be updated.
    Consider the following:

    1. Does the new description contradict the original analysis?
    2. Does the new description provide additional information about ingredients, preparation, or portion sizes?
    3. Does the new description specify dietary restrictions or substitutions?
    4. Does the new description clarify what items are in the image?

    If any of these considerations apply, update the meal analysis accordingly.
    If no changes are needed, return the original analysis unchanged.

    Your response must follow the exact same JSON format as the original analysis.
    """
