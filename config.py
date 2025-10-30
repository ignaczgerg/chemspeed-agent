base_dir = "/ibex/project/c2319/processed_images/vial_images/"
target_size = (1920, 1200)  # (width, height)
batch_size = 6
num_classes = 3
epochs = 5  # epoch 7
validation_split = 0.2
pretrained_path = "./RadImageNet_pytorch/ResNet50.pt"  
binary_classes = False
NUMBER_IMAGES_PER_EXPERIMENT = 5

CACHE_PATH = "/ibex/user/ignaczg/cached_tensors/"